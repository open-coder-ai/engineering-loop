"""Folder mode's project context: a recorded plain folder (loop_paths.py set --folder) stands where a git repo does.

Every function takes the loop_paths module as `lp`, so this file imports nothing from it (loop_paths imports this one).
A folder-mode command either works on the recorded folder or says in one line that a git-only guard is absent here;
it never reports such a guard as passed.
"""
import os
import re
import sys

import interpreter
from loop_paths_say import Later

NO_GIT = "not applicable: no git"
NO_IDENTITY = "git identity: not applicable in folder mode (no git, so no author or committer); nothing checked"
NO_HOOKS = "git hooks: not applicable in folder mode (no git, so no hooks to install or show); nothing installed"
NO_SPECS = ("set --specs: not applicable in folder mode (the specs folder is a plain folder recorded with "
            "{step}); nothing saved")
NOT_FOLDER = " is not inside a git repository, and folder mode is not set for it"
NO_GIT_CHECKS = (2, 4, 5, 10)  # preflight checks that need git or GitHub: origin, default branch, CI, git hooks
AUTO = re.compile(r"^\s*-?\s*Item merges:\s*`?auto\b", re.MULTILINE | re.IGNORECASE)


def set_hint():
    """Return the command that records a folder for folder mode."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_paths.py")
    return interpreter.script_command(script, "set --folder <folder> --specs-folder <specs>")


def recorded(lp, repo):
    """Return (real folder, record) when repo is not in a git repo and is in a recorded folder-mode folder, else None.

    The innermost recorded folder wins. A record without a specs folder raises lp.NotSet.
    """
    if lp.production_root(repo) is not None:
        return None
    real = os.path.realpath(os.path.expanduser(repo))
    try:
        records = lp.folder_records()
    except lp.CannotCheck as error:
        raise lp.NotSet(str(error)) from error
    tops = sorted((top for top in records if lp.inside(real, top)), key=len, reverse=True)
    if not tops:
        return None
    if not isinstance(records[tops[0]].get("specs"), str):
        raise lp.NotSet(Later(lambda: f"the folder-mode record for {tops[0]} has no specs folder; run: "
                                      f"{set_hint()}"))
    return tops[0], records[tops[0]]


def locate(lp, repo, specs=None, owners=True):
    """Return the paths of a recorded folder-mode project as lp.locate does for a git one; raise lp.NotSet when none.

    The folder stands for the production repo, and its specs folder must lie outside it.
    """
    found = recorded(lp, repo)
    if found is None:
        full = os.path.abspath(repo)
        raise lp.NotSet(Later(lambda: f"{full}{NOT_FOLDER}; run: {set_hint()}"))
    top, entry = found
    choices = ((specs, "--specs"), (os.environ.get(lp.ENV_SPECS), lp.ENV_SPECS),
               (entry["specs"], "recorded for this folder"))
    path, source = next((value, where) for value, where in choices if value)
    path = os.path.realpath(os.path.expanduser(path))
    if lp.inside(path, top):
        raise lp.NotSet(f"the specs folder {path} is inside the project folder {top}; specs live outside it")
    if lp.is_home_or_records(path):
        raise lp.NotSet(f"the specs folder {path} is the loop's own folder or its driver records ({lp.home()}); "
                        "choose another folder")
    name = os.path.basename(top)
    folder = os.path.join(path, name)
    settings = os.path.join(folder, lp.SETTINGS)
    for owner in (lp.folder_claim(folder), lp.folder_owner(settings)) if owners else ():
        if owner and not lp.same_repo(owner, top) and owner.rstrip("/") != top.rstrip("/"):
            raise lp.NotSet(f"{folder} belongs to {owner}, not the project folder {top}; "
                            f"choose another specs folder: {set_hint()}")
    return {"production": top, "key": top, "project": name, "specs": path, "folder": folder, "settings": settings,
            "source": source, "layout": lp.layout_of(folder), "folder_mode": True}


def set_specs(lp, args):
    """Answer `set --specs` outside git: one line, exit 0, when the folder is recorded; else the old refusal, exit 2."""
    try:
        found = recorded(lp, args.repo)
    except lp.NotSet:
        found = None
    if found is None:
        print(f"error: {os.path.abspath(args.repo)} is not inside a git repository", file=sys.stderr)
        return 2
    print(NO_SPECS.format(step=set_hint()))
    return 0


def hooks_absent(lp, repo):
    """Print the one-line absence and return True when repo is a recorded plain folder; False in a git repo."""
    try:
        found = recorded(lp, repo)
    except lp.NotSet:
        found = None
    if found:
        print(NO_HOOKS)
    return bool(found)


def check_absent(lp, repo, event):
    """Answer `loop_gate.py check <event>` in a recorded plain folder: one line, never a pass; else None.

    commit and push exit 0; pr and merge keep the exit 2 they have always had there (no loop branch to check).
    """
    if top(lp, repo) is None:
        return None
    print(f"loop rules: not applicable in folder mode (no git): nothing checked before {event}")
    return 2 if event in ("pr", "merge") else 0


def check_merges(ctx):
    """Preflight check 4 in folder mode: skipped, no git; its own extra line refuses `Item merges: auto`."""
    if AUTO.search(ctx["pre"]):
        ctx["after"] = ("fail", (
            "Item merges: 'auto' in preflight.md is refused in folder mode: there is no pull request to merge, and a "
            "person delivers each item; a person must change it and approve again"))
    else:
        ctx["after"] = ("pass", "Item merges: not 'auto' in preflight.md (folder mode refuses auto)")
    return "skipped", NO_GIT


def skip_no_git(ctx):
    """Preflight checks 2, 5 and 10 in folder mode: skipped, not applicable, no git."""
    return "skipped", NO_GIT


def lacks_origin(run, ctx):
    """Say whether a split's start must refuse for want of an origin: never in folder mode, which has no remote."""
    return not ctx.get("folder_mode") and run.run_git(ctx["production"], "remote", "get-url", "origin")[0] != 0


def top(lp, repo):
    """Return the recorded folder-mode folder repo is in, or None; a record that cannot be read is no folder here."""
    try:
        found = recorded(lp, repo)
    except lp.NotSet:
        return None
    return found[0] if found else None


FOLDER_CHECKS = {2: skip_no_git, 4: check_merges, 5: skip_no_git, 10: skip_no_git}


def swap(ctx, number, function):
    """Return the check to run: in folder mode the no-git answer for checks 2, 4, 5 and 10, else the check itself."""
    return FOLDER_CHECKS.get(number, function) if ctx.get("folder_mode") else function


def report(ctx, rules, token, separation):
    """Return preflight's report-only lines: GitHub rules and token rights need git, so folder mode says so instead."""
    first = [f"GitHub rules and token rights: {NO_GIT}"] if ctx.get("folder_mode") else rules(ctx) + token(ctx)
    return first + ([] if ctx["repo_only"] else separation(ctx))
