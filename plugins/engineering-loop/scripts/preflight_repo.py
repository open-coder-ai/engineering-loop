"""Preflight checks 1 to 5 and 10: approval, repo, specs repo, default branch, CI and git hooks."""
import os
import re

import check_backlog
import interpreter
import loop_gate
import loop_paths
import preflight_settings
from preflight_base import HERE, approve_hint, no_gh, no_origin, plain, raw, read, run, unnamed


REPO_NAME = re.compile(r"^[\w.-]+/[\w.-]+$")
SAFE = re.compile(r"^[A-Za-z0-9._-]+$")


def check_approval(ctx):
    """Check 1: the approval matches every file of the project folder."""
    try:
        found = check_backlog.approval_findings(ctx["folder"])
    except ValueError as error:
        return "fail", f"{error}; a person must approve the project: {approve_hint()}"
    if found:
        return "fail", "; ".join(found) + f"; a person must read the change and approve again: {approve_hint()}"
    return "pass", "approval.json matches every file of the project folder"


def check_repo(ctx):
    """Check 2: git and gh work, origin is the production repo named, and the default branch is the one named."""
    repo, text = ctx["root"], ctx["pre"]
    stopped = preflight_settings.settings_stop(repo)
    if stopped:
        return "fail", stopped
    named, default = plain(raw(text, "Production repo")), plain(raw(text, "Default branch")) or "main"
    if not REPO_NAME.match(named) or named == "owner/name":
        return "fail", "'Production repo:' in preflight.md is not owner/name; a person must correct it and approve"
    url = loop_paths.git(repo, "remote", "get-url", "origin")
    if url is None and no_gh(ctx):
        return "skipped", (f"not run: {no_origin(repo)} and no gh, so neither origin nor GitHub was asked about "
                        f"{named}; add origin and install gh to run this check")
    if url is None:
        return "fail", f"the clone has no origin remote; a person must add it: git remote add origin <url of {named}>"
    key = loop_paths.project_key(repo)
    if not loop_paths.same_repo(named, key):
        return "fail", f"origin is {key}, not {named}; a person must point origin at {named} or correct preflight.md"
    owner, name = named.split("/")
    if not (SAFE.match(owner) and SAFE.match(name)):
        return "fail", "'Production repo:' in preflight.md has characters a repo name cannot; a person must fix it"
    without_gh = no_gh(ctx)
    asked = ["api", f"repos/{owner}/{name}", "--jq", ".full_name"]
    code, why = (0, "") if without_gh else run([*ctx["gh"], *asked], repo, 60)
    if code is None:
        return "fail", f"gh does not work ({why}); a person must install the GitHub CLI and run: gh auth login"
    if code != 0:
        return "fail", f"gh cannot read {named}; a person must run gh auth login, or give gh access to that repo"
    head, branches, why = remote_heads(repo, default)
    if why:
        return "fail", f"git cannot read origin ({why}); a person must check the remote and their access to it"
    if head is not None and head != default:
        return "fail", f"origin's default branch is {head}, not {default}; correct preflight.md"
    if default not in branches:
        return "fail", (f"origin has no branch {default}; a person must push {default} to origin (a new repository "
                        "pushes its first commit), or correct 'Default branch:' in preflight.md")
    if without_gh:
        return "skipped", (f"not run: no gh, so GitHub was not asked whether {named} is readable; git reads origin "
                           f"{key}, default branch {default}")
    return "pass", f"git works, gh is signed in, origin is {key}, default branch {default}"


def remote_heads(repo, default):
    """Return (origin's HEAD branch or None, {branch: tip} of origin's default branch, why it could not be read).

    It asks origin itself: a local remote-tracking ref can outlive the branch it tracked."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    code, out = run(["git", "-C", repo, "ls-remote", "--symref", "origin", "HEAD", f"refs/heads/{default}"],
                    repo, 60, env=env)
    if code is None:
        return None, {}, out
    if code != 0:
        lines = out.strip().splitlines()
        return None, {}, lines[-1] if lines else f"git ls-remote exited {code}"
    head, branches = None, {}
    for line in out.splitlines():
        found = re.match(r"^ref: refs/heads/(\S+)\tHEAD$", line)
        listed = re.match(r"^([0-9a-f]{40,64})\trefs/heads/(\S+)$", line)
        head = found.group(1) if found else head
        branches.update({listed.group(2): listed.group(1)} if listed else {})
    return head, branches, ""


def add_hint(top):
    """Return the command that gives the specs repo its remote: a person's step, run at the app's permission prompt."""
    return interpreter.script_command(os.path.join(HERE, "specs_remote.py"), "add", interpreter.path_word(top),
                                      "<https or ssh address of the new repository>")


def check_specs(ctx):
    """Check 3: the specs repo is a git repo outside the production repo, has a remote, and a push to it would work."""
    top = loop_paths.git(ctx["folder"], "rev-parse", "--show-toplevel")
    if top is None:
        return "fail", "the project folder is not inside a git repo; a person must put it in the specs repo"
    top, root = os.path.realpath(top), ctx["root"]
    if top == root or top.startswith(root + os.sep):
        return "fail", (f"the specs repo {top} is inside the production repo; a project run needs one outside, with a "
                        "remote: a person names it with `loop_paths.py set --specs <folder of its clone>`")
    remotes = (loop_paths.git(top, "remote") or "").split()
    if not remotes and no_gh(ctx):
        return "skipped", "not run: no remote and no gh; the specs repo stays on this machine until a remote is added"
    if not remotes:
        return "fail", ("the specs repo has no remote; add one at the app's permission prompt (a person's step, which "
                        f"names the address): {add_hint(top)}")
    remote = "origin" if "origin" in remotes else remotes[0]
    branch = loop_paths.git(top, "symbolic-ref", "--short", "HEAD")
    if not branch:
        return "fail", "the specs repo has no branch checked out; a person must check one out"
    code, _ = run(["git", "-C", top, "push", "--dry-run", remote, f"HEAD:refs/heads/{branch}"], top, 120)
    if code != 0:
        return "fail", f"a push of {branch} to {remote} would fail; a person must run git push --dry-run and fix it"
    return "pass", f"the specs repo has remote {remote} and a push of {branch} would work"


def check_default_branch(ctx):
    """Check 4: nothing in the settings lets the loop push to the default branch; GitHub's own rules are information."""
    text = ctx["pre"]
    default = plain(raw(text, "Default branch")) or "main"
    branch = plain(raw(text, "Project branch"))
    if branch and not loop_paths.PROJECT_BRANCH.match(branch):
        return "fail", (f"the project branch '{branch}' is not one the loop accepts (item sessions refuse it as "
                        "--base); a person must write project/ then lowercase letters, digits and single hyphens, "
                        "and approve again")
    settings = read(ctx["settings"]) or ""
    found = re.search(r"^\s*-\s*Merge policy:\s*(.*)$", settings, re.MULTILINE)
    left = found and plain(found.group(1).split("<!--")[0]).lower() == "auto"
    ignored = f"; 'Merge policy: auto' in the settings is ignored: only a person merges into {default}" if left else ""
    if raw(text, "Item merges"):
        ignored += "; 'Item merges' in preflight.md is ignored: the driver delivers items by fast-forward"
    enforced, why = ctx["rules"](loop_paths.project_key(ctx["root"]), default)
    seen = f"GitHub requires a status check on {default}" if enforced else f"GitHub rules not confirmed ({why})"
    return "pass", f"no setting lets the loop push to {default}; for information: {seen}{ignored}"


def check_ci(ctx):
    """Check 5: what GitHub requires on the default branch and how its latest CI run ended; never a pass unconfirmed."""
    default = plain(raw(ctx["pre"], "Default branch")) or "main"
    key = loop_paths.project_key(ctx["root"])
    enforced, why = ctx["rules"](key, default)
    named = [plain(part) for part in (raw(ctx["pre"], "CI") or "").split(",")]
    named = tuple(part for part in named if part and not unnamed(part) and part != "workflow names")
    state, detail = ctx["ci_runs"](key, default, named) if ctx.get("ci_runs") else ("unknown", "CI runs were not asked")
    required = f"GitHub requires a status check on {default}" if enforced else why
    if state == "failure":
        return "fail", f"CI failed: {detail}; {required}; a person must get CI green on {default}"
    if state in ("blocked", "none"):  # CI does not run: never a pass, never a stop (billing would end every run)
        return "skipped", f"CI: not running ({detail}); verification relies on local checks only; {required}"
    if state == "success" and enforced:
        return "pass", f"{required}; {detail}"
    if state == "success":
        return "skipped", f"{why}; {detail}; whether CI runs on pull requests into {default} is for the agent to read"
    return "skipped", (f"CI unknown, not confirmed passing: {detail}; {required}; the agent reads .github/workflows "
                       "and tells the person (idea-to-pr step 7)")


def check_hooks(ctx):
    """Check 10: the loop's git hooks are installed in this clone."""
    if loop_gate.hooks_installed(ctx["root"]):
        return "pass", "the loop's git hooks are installed in this clone"
    run = interpreter.script_command(os.path.join(HERE, "loop_gate.py"), "git-hooks install")
    return "fail", f"the loop's git hooks are not installed here; a person must run: {run}"
