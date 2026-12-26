"""Open a lean run (set-up check, folder, branch, record) and load its context for every later step."""
import contextlib
import io
import json
import os
import sys
from types import SimpleNamespace

import check_settings
import close_witness
import interpreter
import lean_facts_tree
import lean_kept
import lean_modules
import loop_paths
import loop_run_ended
import preflight_settings
from gate_base import git
from loop_md import read_text, stop, write_atomic

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
FLAG_NAMES = ("issue", "care", "no_questions", "model_write", "model_review")
OLD_RUN = ("{name} has a run of the old small path: finish it with version 0.3.154, or start again under another "
           "name; the branch stays")
FULL_RUN = ("{name} has an unfinished run on the full path; go on with it by /engineering-loop:run --full, or take "
            "another name")


class Refused(Exception):
    """A run may not open or go on; the words say why (exit 1)."""


def has_origin(repo):
    """Say whether there is a remote named origin; a remote of another name is none of the run's."""
    return "origin" in git(repo, "remote").split()


def shown(*parts):
    """Return a path as printed: forward slashes."""
    return os.path.join(*parts).replace("\\", "/")


def process(argv, cwd, timeout=600, stdin=None):
    """Start a program in a folder, hardened as every start of the loop is; return the finished process."""
    argv, env = loop_paths.harden(argv, cwd, None)
    return loop_run_ended.run_ended(argv, executable=interpreter.started(argv), cwd=cwd, env=env, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", input=stdin, check=False,
                                    timeout=timeout)


def script(repo, name, *args, stdin=None):
    """Run a plugin script in the production repo; return the finished process."""
    return process([sys.executable, shown(SCRIPTS, name), *args], repo, stdin=stdin)


def q(*words):
    """Return the one command of the lean path as a line to type."""
    return interpreter.script_command(shown(SCRIPTS, "lean_step.py"), *words)


def top(repo):
    """Return the production repo's top folder."""
    return git(repo, "rev-parse", "--show-toplevel").strip()


def branch_of(repo):
    """Return the branch the repo is on."""
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()


def feature_of(repo):
    """Return the feature of the loop branch the repo is on, or None."""
    on = loop_paths.FEATURE_BRANCH.match(branch_of(repo))
    return on.group(1) if on else None


def reserve(repo, name):
    """Return the feature's spec folder, reserving it in the single split when it has none."""
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    if spec:
        return spec
    import loop_features  # here: only an opening needs it
    for words in (("split", "add", "--single"), ("add", "--name", name, "--split", "single")):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = loop_features.main([*words, "--repo", repo], light=True)
        if code and words[0] == "add":
            raise Refused(f"the name {name} was not reserved: {said.getvalue().strip()[-300:]}\n"
                          "A taken name is never given a suffix: ask the person for another")
    return loop_paths.feature_dir(loop_paths.locate(repo), name)


def make_branch(repo, name, default, fresh=False):
    """Check out loop/[name], cut from the up-to-date default branch when it is new. With `fresh` (a run that opens)
    a branch of that name is cut anew: the opening has already stopped on one that holds commits of its own."""
    branch = f"loop/{name}"
    there = process(["git", "-C", repo, "rev-parse", "-q", "--verify", f"refs/heads/{branch}"], repo).returncode == 0
    if branch_of(repo) == branch and not fresh:
        return
    if there and not fresh:
        git(repo, "checkout", "-q", branch)
        return
    start = default
    if has_origin(repo):
        git(repo, "fetch", "-q", "origin", default)
        start = f"origin/{default}"
        if not fresh and git(repo, "ls-remote", "origin", f"refs/heads/{branch}", check=False):
            git(repo, "fetch", "-q", "origin", f"refs/heads/{branch}")  # the run's work, as pushed
            start = "FETCH_HEAD"
    git(repo, "checkout", "-q", "--no-track", "-B" if fresh else "-b", branch, start)


def issue_request(repo, run, number):
    """Write the request from a GitHub issue: its author checked; its body, and the comments of people with write
    access, scrubbed."""
    done = process(["gh", "issue", "view", str(number), "--json", "author,title,body,comments,url"], repo, 60)
    if done.returncode:
        stop(f"gh could not read issue {number}: {done.stderr.strip()[:200]}")
    issue = json.loads(done.stdout)
    slug = "/".join(issue["url"].split("/")[3:5])

    def write_access(login):
        return script(repo, "check_author.py", slug, login)

    def scrubbed(text):
        found = script(repo, "scrub_content.py", stdin=text)
        if found.returncode:
            stop(f"scrub_content.py refused issue {number}'s text; do not read the original: report it\n"
                 + found.stderr[:300])
        if found.stderr.strip():
            print(found.stderr.strip())
        return found.stdout

    author = write_access(issue["author"]["login"])
    if author.returncode:
        raise Refused(f"issue {number} is not a request: {(author.stdout + author.stderr).strip()}. A person may "
                      "give the request again")
    parts = [scrubbed(f"# {issue['title']}\n\n{issue['body']}")]
    parts += [scrubbed(item["body"]) for item in issue["comments"]
              if write_access(item["author"]["login"]).returncode == 0]
    write_atomic(os.path.join(run, "request.md"), f"Issue #{number}\n\n" + "\n\n---\n\n".join(parts) + "\n")


def old_small_run(spec):
    """Say whether the folder holds a run begun on the small path that went before this one."""
    try:
        held = close_witness.held().get("quick_started", {})
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the record in the loop's home ({error}); a person fixes or removes it")
    return os.path.realpath(spec) in held or os.path.exists(os.path.join(spec, ".run", "critic-review.json"))


def refuse_other_run(spec, name):
    """Refuse a folder that holds a run of another path that this command must not take over."""
    import lean_record
    if not spec or lean_record.is_lean(spec):
        return
    if old_small_run(spec):
        raise Refused(OLD_RUN.format(name=name))
    if os.path.exists(os.path.join(spec, ".run", "progress.md")):
        raise Refused(FULL_RUN.format(name=name))


def setup_stop(repo):
    """Return why nothing may start in this checkout, or None."""
    return lean_modules.refusal(repo) or preflight_settings.settings_stop(repo)


def check_settings_lines(path):
    """Refuse a settings file that lacks a line a run reads."""
    wrong = check_settings.problems(check_settings.read(path), path, check_settings.QUICK)
    if wrong:
        said = "; ".join(f"{label}: {why}" for label, why in wrong)
        raise Refused(f"the settings file {shown(path)} is the person's and lacks: {said}. Tell them")


def base_of(repo, default):
    """Return the commit the run's branch left the default branch at."""
    return git(repo, "merge-base", "HEAD", f"origin/{default}" if has_origin(repo) else default).strip()


def keep_flags(spec, given):
    """Add this call's flags to the run's and return them all."""
    import lean_record
    held = lean_record.get(spec, "flags") or {}
    merged = {**held, **{name: value for name, value in given.items() if value}}
    if merged != held:
        lean_record.put(spec, "flags", merged)
    return merged


def open_run(repo, name, given):
    """Reserve the folder, cut the branch and start the record; a second call keeps what the first made."""
    import lean_runs  # here: it imports this module
    import lean_record
    there = lean_kept.before(repo)  # before anything is made
    paths = loop_paths.locate(repo)
    check_settings_lines(paths["settings"])
    spec = loop_paths.feature_dir(paths, name)
    refuse_other_run(spec, name)
    default = default_branch(paths["settings"])
    spec = reserve(repo, name)
    run = os.path.join(spec, ".run")
    lean_facts_tree.note_untracked(run, repo)
    lean_kept.first(spec, run, there)
    lean_runs.came_from(spec, repo)
    make_branch(repo, name, default, fresh=True)
    lean_record.start(spec, repo, base_of(repo, default))
    keep_flags(spec, given)


def resume(repo, spec, given):
    """Go back on the run's branch with the flags this call adds; return the flags as they were."""
    import lean_record
    make_branch(repo, os.path.basename(spec), default_branch(loop_paths.locate(repo)["settings"]))
    before = dict(lean_record.get(spec, "flags") or {})
    keep_flags(spec, given)
    return before


def ensure_request(ctx):
    """Write an issue's request when the run has none yet: at open, or after a break."""
    if ctx.flags.get("issue") and not os.path.exists(os.path.join(ctx.run, "request.md")):
        issue_request(ctx.repo, ctx.run, ctx.flags["issue"])


def default_branch(settings):
    """Return the default branch the settings file names, else main."""
    text = read_text(settings) if os.path.isfile(settings) else ""
    return (check_settings.line_of(text, "Default branch") or "").strip("`[]") or "main"


def load(repo="."):
    """Return the context of the run whose loop branch the repo is on: each step's ctx."""
    import lean_record
    repo = top(repo)
    name = feature_of(repo)
    paths = loop_paths.locate(repo)
    spec = loop_paths.feature_dir(paths, name) if name else None
    if not spec or not lean_record.is_lean(spec):
        stop(f"no lean run on this branch ({branch_of(repo)}); start one with: {q('next', 'new-task')}")
    import lean_runs  # here: it imports this module
    settings = lean_runs.seen_settings(spec, paths["settings"])
    default = default_branch(settings)
    lean_kept.restore(spec, os.path.join(spec, ".run"))
    return SimpleNamespace(
        repo=repo, spec=spec, run=shown(spec, ".run"), feature=name, branch=f"loop/{name}",
        base=lean_record.start(spec, repo, base_of(repo, default)), default=default, settings=settings,
        flags=dict(lean_record.get(spec, "flags") or {}))
