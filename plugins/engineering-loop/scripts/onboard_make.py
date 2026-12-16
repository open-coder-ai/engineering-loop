"""The steps onboarding makes: each records its own undo, so a failure later leaves nothing behind."""
import contextlib
import datetime
import io
import os
import re
import subprocess
import sys

import check_settings
import gate_hooks
import ignore_build_output
import loop_paths
from onboard_undo import first_missing_parent

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
TO_DETECT = "[to detect]"  # the commands a run finds by reading the repo; the setup skill fills them in


class StepFailed(Exception):
    """A step could not be made; the message says what to do."""


def quiet(function, *args):
    """Run a loop_paths command in this process; return (exit code, what it printed on stdout and stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = function(list(args))
    return code, (out.getvalue() + err.getvalue()).strip()


def set_line(text, label, value):
    """Return the settings text with the value of the `- Label:` line replaced and its comment kept."""
    def swap(found):
        """Rebuild the line: the label, the new value, the template's own comment."""
        comment = found.group(1)
        return f"- {label}: {value}" + (f"   {comment}" if comment else "")
    return re.sub(rf"^- {re.escape(label)}:(?:[^<\n]*)(<!--.*)?$", swap, text, count=1, flags=re.MULTILINE)


def settings_text(template, plan):
    """Return the complete settings file for a plan: every template line, in order, the required ones filled."""
    text = template.replace("[project]", plan["name"], 1)
    groups = " · ".join(f"{group} [{plan['models'][group]}]" for group in check_settings.GROUPS)
    on = datetime.date.today().isoformat()
    for label, value in (
        ("Production repo", plan["key"]), ("Default branch", plan["branch"]), ("Merge policy", "pr-only"),
        ("Allowed without asking", "nothing"), ("Guardrails", plan["guardrails"]),
        ("Guardrail offer", f"{plan['chock']} on {on}"), ("Template for new projects", "none"),
        ("Paths the loop must not change", "none"), ("Sensitive paths", "none"), ("Models", groups),
        ("Commit subjects", "conventional"), ("Small-task line", "5 files"),
        ("Budget per run", f"{plan['runs']} agent runs · {plan['tokens']} tokens"),
        *((label, TO_DETECT) for label in ("Install", "Unit tests", "Integration tests", "End-to-end tests",
                                           "Lint / format / type check", "Run locally (for smoke checks)", "CI")),
    ):
        text = set_line(text, label, value)
    return text


def default_branch(root):
    """Return the default branch: origin's, else the branch HEAD names (a new repository's own), else main."""
    named = loop_paths.git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or ""
    if named.startswith("origin/"):
        return named[len("origin/"):]
    try:
        with open(os.path.join(root, ".git", "HEAD"), encoding="utf-8") as handle:
            head = handle.read().strip()
    except OSError:
        return "main"
    return head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else "main"


def git_init(plan, undo):
    """Make the production folder a git repository; undo removes the .git folder this run made."""
    path = os.path.join(plan["root"], ".git")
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
        if made:
            undo.remove_tree("the specs folder", made)
        code, _, error = loop_paths.run_git(path, "init", "-q")
        if code != 0:
            raise StepFailed(f"git init in the specs folder {path} failed: {error}")
    undo.restore_file("the specs repo's .gitignore", os.path.join(path, loop_paths.IGNORE))
    undo.restore_file("the saved links", os.path.join(loop_paths.home(), "repos.json"))
    home_made = first_missing_parent(loop_paths.home())
    if home_made:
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
        raise StepFailed(said)


def settings_file(plan, paths, undo):
    """Write the complete settings file, claim the project folder; return the files to commit (specs-relative)."""
    if not os.path.isdir(paths["folder"]):
        undo.remove_tree("the project folder in the specs repo", first_missing_parent(paths["folder"]))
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
    names = [name for name in gate_hooks.HOOK_CHECKS if gate_hooks.hook_state(os.path.join(folder, name)) == "absent"]
    undo.add("the git hooks", lambda: [os.remove(os.path.join(folder, name)) for name in names
                                       if gate_hooks.hook_state(os.path.join(folder, name)) == "ours"])
    result = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "git-hooks", "install", "--repo",
                             plan["root"]], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise StepFailed("the git hooks were not installed: " + (result.stdout + result.stderr).strip()
                         + " (run again with --git-hooks no to go on without them)")


def commit(plan, paths, files):
    """Commit the settings file (and the claim) on the specs repo's own branch; the last step, so it needs no undo."""
    loop_paths.must(paths, "stage the settings file", "add", "--", *files)
    loop_paths.must(paths, "commit the settings file", "commit", "-q", "-m",
                    f"Add the engineering loop settings for {plan['name']}", "--", *files)
