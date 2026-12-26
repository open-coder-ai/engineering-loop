"""The steps onboarding makes: each records its own undo, so a failure later leaves nothing behind."""
import argparse
import contextlib
import datetime
import io
import os
import re

import check_settings
import gate_hook_write
import gate_hooks
import ignore_build_output
import loop_gate
import loop_paths
import onboard_detect
import onboard_remote
from onboard_undo import first_missing_parent, never_replace

TO_DETECT = check_settings.TO_DETECT


class StepFailed(Exception):
    """A step could not be made; the message says what to do."""


def quiet(function, *args):
    """Run a loop_paths command in this process; return (exit code, what it printed on stdout and stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = function(list(args))
    return code, (out.getvalue() + err.getvalue()).strip()


def set_line(text, label, value, note=None):
    """Return the settings text with the value of the `- Label:` line replaced; the template's comment is kept
    unless a note (a first-run mark, as a comment) replaces it."""
    def swap(found):
        """Rebuild the line: the label, the new value, the template's own comment or the note."""
        comment = f"<!-- {note} -->" if note else found.group(1)
        return f"- {label}: {value}" + (f"   {comment}" if comment else "")
    return re.sub(rf"^- {re.escape(label)}:(?:[^<\n]*)(<!--.*)?$", swap, text, count=1, flags=re.MULTILINE)


def settings_text(template, plan):
    """Return the complete settings file for a plan: every template line, in order, the required ones filled."""
    text = template.replace("[project]", plan["name"], 1)
    groups = " · ".join(f"{group} [{plan['models'][group]}]" for group in check_settings.GROUPS)
    on = datetime.date.today().isoformat()
    chock = "not offered by the short setup" if plan.get("short") else plan["chock"]
    for label, value in (
        ("Production repo", plan["key"]), ("Default branch", plan["branch"]), ("Merge policy", "pr-only"),
        ("Allowed without asking", "nothing"), ("Guardrails", plan["guardrails"]),
        ("Guardrail offer", f"{chock} on {on}"), ("Template for new projects", "none"),
        ("Paths the loop must not change", "none"), ("Sensitive paths", "none"), ("Models", groups),
        ("Commit subjects", "conventional"), ("Small-task line", "5 files"),
        ("Budget per run", f"{plan['runs']} agent runs · {plan['tokens']} tokens"),
        *((label, TO_DETECT) for label in ("Install", "Unit tests", "Integration tests", "End-to-end tests",
                                           "Lint / format / type check", "Run locally (for smoke checks)", "CI")),):
        text = set_line(text, label, value)
    return first_run_lines(text, plan) if plan.get("detected") else text


def first_run_lines(text, plan):
    """Return the settings text with the detected commands filled and every default marked as one the person may
    change. A command that failed is not written as working: it stays [to detect] with the reason beside it."""
    found, facts = plan["detected"], onboard_detect.table()
    for label in ("Merge policy", "Commit subjects", "Small-task line"):
        text = set_line(text, label, re.search(rf"^- {label}: (.*?)(?: +<!--|$)", text, re.MULTILINE).group(1),
                        onboard_detect.MARK_DEFAULT)
    if (plan["runs"], plan["tokens"]) == (80, str(facts["first_run_tokens"])):
        text = set_line(text, "Budget per run", f"80 agent runs · {plan['tokens']} tokens",
                        onboard_detect.MARK_DEFAULT + ": a cap, so a first run cannot spend without limit")
    for key, label in (("install", "Install"), ("unit", "Unit tests"), ("lint", "Lint / format / type check")):
        one = found["commands"].get(key)
        if key == "lint" and plan.get("no_models") and one and one["state"] == "failed":  # a lean run judges it
            text = set_line(text, label, f"`{one['command']}`", f"detected from {one['source']}; it fails today")
        elif key == "lint" and plan.get("short") and (not one or one["state"] == "failed"):
            why = f": `{one['command']}` {one['said']}" if one else ""
            text = set_line(text, label, "`none`", onboard_detect.MARK_DEFAULT + why)
        elif one and one["state"] != "failed":
            each = [one, *(more for more in one.get("more", []) if more["state"] != "failed")]
            text = set_line(text, label, ", ".join(f"`{more['command']}`" for more in each),
                            "; ".join(f"detected from {more['source']}; {more['said']}" for more in each))
        elif one:
            text = set_line(text, label, TO_DETECT, f"`{one['command']}` from {one['source']} {one['said']}: not "
                            "recorded as working")
        elif key == "install":  # nothing to install is a normal answer: a default, not a question
            text = set_line(text, label, "`none`", onboard_detect.MARK_DEFAULT)
        else:
            text = set_line(text, label, TO_DETECT, "no command found in the repo's own files")
    if build := onboard_detect.build_command(plan["root"]):  # its own line only where there is one
        text = re.sub(r"(?m)^- Unit tests:", lambda unit: f"- Build: `{build}`   <!-- detected; run in a clean copy "
                      f"when a test there needs what it makes -->\n{unit.group(0)}", text, count=1)
    for label in ("Integration tests", "End-to-end tests", "Run locally (for smoke checks)"):
        text = set_line(text, label, "`none`", onboard_detect.MARK_DEFAULT)
    text = set_line(text, "CI", ", ".join(found["ci"]) or "none", "detected from the repo's CI files")
    return set_line(text, "Default branch", found["branch"], "detected from git")


def default_branch(root):
    """Return the default branch: origin's, else the branch HEAD names (a new repository's own), else main."""
    named = loop_paths.git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or ""
    if named.startswith("origin/"):
        return named[len("origin/"):]
    head = onboard_detect.text_of(root, os.path.join(".git", "HEAD")).strip()  # '' when there is none
    on = head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else "main"
    if not loop_paths.FEATURE_BRANCH.match(on):  # a run's own is never the default
        return on
    there = (loop_paths.git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads/ma*") or "").split()
    return "master" if "master" in there and "main" not in there else "main"


def git_init(plan, undo):
    """Make the production folder a git repository; undo removes the .git folder this run made."""
    path = os.path.join(plan["root"], ".git")
    plan["root_made"] = True
    code, _, error = loop_paths.run_git(plan["root"], "init", "-q")
    undo.remove_tree("the .git folder made in the project folder", path)
    if code != 0:
        raise StepFailed(f"git init in {plan['root']} failed: {error}")


def build_output(plan, undo):
    """Append the language's build-output lines to the production .gitignore (a repo with no commit yet)."""
    undo.restore_file("the project's .gitignore", os.path.join(plan["root"], ".gitignore"))
    table = ignore_build_output.load_table()
    ignore_build_output.add(plan["root"], ignore_build_output.detect(plan["root"], table), table)


def specs_repo(plan, undo):
    """Create the specs repo as a new local git repository when it is not there; save the link to it."""
    path = plan["specs"]
    if not os.path.isdir(os.path.join(path, ".git")):
        made = first_missing_parent(path)
        os.makedirs(path, exist_ok=True)
        undo.remove_tree("the specs folder" if made else "the .git folder made in the specs folder",
                         made or os.path.join(path, ".git"))
        plan["specs_made"] = True
    undo.restore_file("the specs repo's .gitignore", os.path.join(path, loop_paths.IGNORE))
    undo.restore_exclude(path, plan["root"])
    undo.restore_file("the claim of the project folder", os.path.join(path, plan["name"], loop_paths.CLAIM))
    undo.restore_file("the saved links", os.path.join(loop_paths.home(), "repos.json"))
    if home_made := first_missing_parent(loop_paths.home()):
        undo.remove_tree("the loop's own folder", home_made)
    code, said = quiet(loop_paths.main, "set", "--repo", plan["root"], "--specs", path, "--init", "--name",
                       plan["name"])
    if code != 0:
        raise StepFailed(said)
    return loop_paths.resolve(plan["root"])


def identity(plan):
    """Stop when git names no author or committer in the production clone or the specs clone."""
    code, said = quiet(loop_paths.main, "identity", "--repo", plan["root"])
    if code != 0:
        made = [path for key, path in (("root_made", plan["root"]), ("specs_made", plan["specs"])) if plan.get(key)]
        if made:  # the run takes these back: a setting in them would go with them, so the fix is the account's
            said = said.partition("Commit nothing as the agent.")[0].rstrip() + (
                f"\nThis run made {' and '.join(made)} and takes it back, so set the identity for your account, "
                'then run again: git config --global user.name "Their Name" && git config --global user.email '
                '"them@example.com"')
        raise StepFailed(said)


def settings_file(plan, paths, undo):
    """Write the complete settings file, claim the project folder; return the files to commit (specs-relative)."""
    never_replace(paths["settings"], plan["specs"])
    if not os.path.isdir(paths["folder"]):
        undo.remove_tree("the project folder in the specs repo", first_missing_parent(paths["folder"]))
    undo.restore_file("the claim of the project folder", os.path.join(paths["folder"], loop_paths.CLAIM))
    undo.restore_file("the settings file", paths["settings"])  # a folder that was there keeps what it held before
    os.makedirs(paths["folder"], exist_ok=True)
    claim = loop_paths.claim_folder(paths)
    with open(check_settings.TEMPLATE, encoding="utf-8") as handle:
        text = settings_text(handle.read(), plan)
    loop_paths.write_atomic(paths["settings"], text)
    wrong = check_settings.problems(text, paths["settings"])
    if wrong:
        raise StepFailed("the settings file written from the template fails its own check: "
                         + "; ".join(f"{label}: {why}" for label, why in wrong))
    files = [paths["settings"], *([claim] if claim else [])]
    ignore = os.path.join(plan["specs"], loop_paths.IGNORE)
    return [os.path.relpath(path, plan["specs"]) for path in (*files, *([ignore] if os.path.exists(ignore) else []))]


def git_hooks(plan, undo):
    """Install the loop's git hooks in the production clone; undo removes the hook files this run wrote."""
    folder = gate_hooks.hooks_folder(plan["root"])
    own = gate_hook_write.own_hook_state
    names = [name for name in gate_hooks.HOOK_CHECKS if own(os.path.join(folder, name)) == "absent"]
    undo.add("the git hooks", lambda: [os.remove(os.path.join(folder, name)) for name in names
                                       if own(os.path.join(folder, name)) == "ours"])
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = loop_gate.git_hooks(argparse.Namespace(action="install", repo=plan["root"]))
    if code != 0:
        raise StepFailed("the git hooks were not installed: " + (out.getvalue() + err.getvalue()).strip()
                         + " (run again with --git-hooks no to go on without them)")


def commit(plan, paths, files):
    """Commit the settings file (and the claim) on the specs repo's own branch; the last step, so it needs no undo.
    Files that equal HEAD (a rerun after the person removed only the settings file writes the same one) need none."""
    loop_paths.must(paths, "stage the settings file", "add", "--", *files)
    if loop_paths.run_git(paths["specs"], "diff", "--cached", "--quiet", "--", *files)[0] == 0:
        return
    result = []

    def attempt():
        """Commit once; keep git's whole answer (it prints "nothing to commit" and the like on stdout)."""
        code, out, error = loop_paths.run_git(paths["specs"], "commit", "-q", "-m",
                                              loop_paths.subject("onboard_settings", name=plan["name"]), "--", *files)
        result[:] = [out, error]
        return code, error
    if loop_paths.waiting_out_index_lock(attempt)[0] != 0:
        # the undo restores files, not the index
        loop_paths.run_git(paths["specs"], "restore", "--staged", "--", *files)
        said = " ".join(text for text in result if text) or "git gave no reason"
        raise StepFailed(f"could not commit the settings file in {plan['specs']}: {said}")


def github_remote(plan):
    """Create the private GitHub specs repository and make it the specs repo's origin (the last step before the commit,
    since a GitHub repository is not taken back: a failure after it says it stays and the next run reuses it)."""
    if plan["remote"] != "github" or loop_paths.run_git(plan["specs"], "remote", "get-url", "origin")[0] == 0:
        return  # a folder with its own remote keeps it
    try:
        url = onboard_remote.make_github(plan)
    except ValueError as error:
        raise StepFailed(str(error)) from error
    plan["created"] = f"{plan['github_owner']}/{plan['name']}-specs"
    url, plan["specs_form"] = onboard_remote.form(plan["specs"], url)
    code, _, error = loop_paths.run_git(plan["specs"], "remote", "add", "origin", url)
    if code != 0:
        raise StepFailed(f"could not add the remote {url} in {plan['specs']}: {error}")
    loop_paths.ANCHORS.pop(os.path.realpath(plan["specs"]), None)  # this step changed the config: take its hash anew


def next_line(settings):
    """Return the closing line: how many commands the session fills in next (it is not the person's to edit)."""
    try:
        with open(settings, encoding="utf-8") as handle:
            left = check_settings.undetected(handle.read())
    except OSError:
        left = 0
    if not left:
        return "onboard: next: the settings file is complete; the session goes on"
    return (f"onboard: next: the session fills the {left} commands marked {TO_DETECT} in the settings file "
            "(it runs each once), then goes on; you edit nothing")
