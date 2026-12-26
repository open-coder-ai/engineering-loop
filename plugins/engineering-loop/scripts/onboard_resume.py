"""A rerun after "committed, not pushed" finishes the pushes that are left, and does nothing else."""
import os
import re

import loop_paths
import onboard_project as project_repo
import onboard_remote as remote

GITHUB = re.compile(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")


def unpushed(folder):
    """Say whether the folder has an origin that its branch is not on (never pushed, or commits ahead of it)."""
    if loop_paths.run_git(folder, "remote", "get-url", "origin")[0] != 0:
        return False
    if loop_paths.run_git(folder, "rev-parse", "--verify", "-q", "HEAD")[0] != 0:
        return True
    code, out, _ = loop_paths.run_git(folder, "rev-list", "--count", "@{u}..HEAD")
    return code != 0 or out.strip() != "0"


def finish(args):
    """Return None when no push is left (the run goes on and refuses a settings file that is there), else push what is
    left, with the messages of a run, and return the exit code."""
    root = loop_paths.production_root(os.path.realpath(args.repo))
    try:
        paths = loop_paths.resolve(root) if root else None
    except loop_paths.NotSet:
        return None
    if not paths or not os.path.exists(paths["settings"]):
        return None
    plan = {"root": root, "specs": paths["specs"], "project_created": None, "project_form": None,
            "remote": args.remote}
    if args.project_remote == "github" and unpushed(root):
        origin = loop_paths.git(root, "remote", "get-url", "origin") or ""
        found = GITHUB.search(origin)
        plan["project_created"] = found.group(1) if found else origin
    left = unpushed(paths["specs"])
    if left and args.remote != "github":
        print(f"onboard: {remote.STAYS}: `--remote github` pushes them")
        left = False
    if not (plan["project_created"] or left):
        return None
    pushed, project_line, kept = project_repo.pushes(plan)
    if kept:
        return project_repo.stopped(kept, project_line)
    print(f"onboard: done: the pushes that were left are finished (specs repo {plan['specs']})")
    print("onboard: specs remote: " + ("pushed to origin" if pushed else "none"))  # none: not asked, or no origin
    if project_line:
        print("onboard: " + project_line)
    return 0

