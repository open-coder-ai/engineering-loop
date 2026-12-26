"""What `onboard.py status` says: the folder-mode line, the ready lines, and what a run would make."""
import os
import sys

import check_settings
import loop_paths
import onboard_detect
import onboard_remote as remote
import records_setup


def folder_mode(repo):
    """Return the line for a plain folder that has folder mode recorded (git setup does not apply to it), else None."""
    try:
        real = os.path.realpath(repo)
        entry = loop_paths.folder_records().get(real)
    except loop_paths.CannotCheck:
        return None
    if entry is None:
        return None
    return (f"onboard: folder mode is recorded for {real}: the specs repo, the settings file and the git hooks are "
            "for a git repository and are not set up for a plain folder; nothing more to ask")


def ready(paths):
    """Return the ready line, and a second line when settings commands are still [to detect] (ready to go on, not yet
    ready to run)."""
    line = f"onboard: ready (specs for {paths['key']} go to {paths['folder']})"
    left = check_settings.undetected(check_settings.read(paths["settings"]))
    if left:
        line += (f"\nonboard: {left} command line{'s' if left != 1 else ''} still {check_settings.TO_DETECT}: the "
                 "session fills them in, so a run cannot use them yet")
    return line


def needed(plan):
    """Print what a run would make and what the person must answer."""
    print("onboard: setup needed")
    print(f"project: {plan['name']}")
    print(f"git: {'repository' if plan['is_repo'] else 'not a repository (ask once: git init, recommended)'}")
    print(f"specs repo: {plan['specs']} ({'exists' if os.path.isdir(plan['specs']) else 'a new local repository'})")
    if plan["is_repo"] and (old := records_setup.old_notes(plan["root"], loop_paths)):
        print(old)
    login = remote.owner()
    print("remote: none, the notes stay on this machine. A project of several features needs one: " + (
        f"--remote github, a private {login}/{plan['name']}-specs made with gh" if login else
        "gh is not signed in: use an ssh remote (--specs <clone>)"))
    print("project remote: " + ("kept: the folder has an origin" if plan["origin"] else
          (f"github, a private {login}/{plan['name']} made with gh from this folder (first commit, push; "
           "recommended)") if login else "none: gh is not signed in"))
    print("ask together, once: the model of each group (explore, write, review, lead), the budget (default 80 agent "
          f"runs, a cap of {onboard_detect.table()['first_run_tokens']} tokens), Chock (repo, agent, both, none) and "
          "git hooks (recommended: yes); when idea-to-pr started setup, the split name too (recommended: release-1)")


def failed(plan, error, left):
    """Print why a run failed, what stays on GitHub and what could not be removed."""
    print(f"onboard: failed: {error}", file=sys.stderr)
    if plan.get("created"):
        print(f"the private GitHub repository {plan['created']} was made and stays empty: the next run reuses it",
              file=sys.stderr)
    if plan.get("project_created"):
        print(f"the private GitHub repository {plan['project_created']} was made and stays empty: the next run "
              "reuses it", file=sys.stderr)
    print("nothing was kept: " + ("nothing was made, or all of it was removed" if not left else
          "could not remove: " + "; ".join(left) + " (remove these by hand)"), file=sys.stderr)
