"""Stand-in for the end: commit, push, pull request, then done, one printed line each."""
import os
import subprocess

import lean_open
import lean_record


class CannotShip(Exception):
    """The end could not check."""


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False).stdout


def ship(ctx):
    """Return (what to say, the next line or '')."""
    if os.path.exists(os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "cannot-ship")):
        raise CannotShip("the host did not answer")
    after = lean_open.q("next", ctx.feature)
    changed = set(lean_record.get(ctx.spec, "facts")["files"]["changed"])
    status = _git(ctx.repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    names = sorted(entry[3:] for entry in status.split("\0") if entry and entry[3:] in changed)
    if names:
        words = " ".join(names)
        return "Commit the work.", f"git add -- {words} && git commit -q -s -m 'feat: {ctx.feature}' && {after}"
    pushed = _git(ctx.repo, "rev-parse", f"refs/remotes/origin/{ctx.branch}").strip()
    if pushed != _git(ctx.repo, "rev-parse", "HEAD").strip():
        return "Push.", f"git push -q -u origin {ctx.branch} && {after}"
    opened = os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "opened-" + os.path.basename(ctx.repo))
    if not os.path.exists(opened):
        return "Open the pull request.", f"gh pr create --fill && {after}"
    left = lean_record.get(ctx.spec, "facts")
    missing = [point["id"] for point in left["points"] if point["state"] == "not-done"]
    undone = f" Not done: {', '.join(missing)}." if missing else ""
    return "Done: a pull request is open." + undone, ""
