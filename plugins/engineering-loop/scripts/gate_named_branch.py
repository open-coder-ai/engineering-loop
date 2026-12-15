"""Judge a named loop branch by its remote-tracking ref, not by what the clone has checked out.

`loop_gate.py check pr|merge --branch loop/[name]` fetches origin, then the rules read refs/remotes/origin/loop/[name]
against the project (or default) branch's remote-tracking ref. Without --branch the checked-out branch is judged as
before.
"""
import re

import loop_paths
from gate_base import BRANCH, CannotCheck

NOT_PUSHED = "remote: the branch has no upstream. Push the branch first; a pull request holds what is pushed."
NAME = re.compile(r"loop/[A-Za-z0-9][A-Za-z0-9._/-]*\Z")


def fetch(repo, *refspecs):
    """Fetch origin quietly, then each refspec; return the error text of the first that fails, else None."""
    for specs in ((), *[(one,) for one in refspecs]):
        code, _, error = loop_paths.run_git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                                            "origin", *specs)
        if code != 0:
            return f"git fetch origin {' '.join(specs)}: {error or 'it failed'}".replace("  ", " ")
    return None


def resolve(repo, branch, base=None):
    """Return (head, findings): the remote-tracking ref to judge and, when it does not exist, the refusal.

    The branch must be a loop/ branch by name; origin is fetched first, the branch and the base branch by name too.
    """
    if not NAME.match(branch or "") or not BRANCH.match(branch) or ".." in branch:
        raise CannotCheck(f"--branch {branch!r} is not a loop/[name] branch")
    failed = fetch(repo, f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
    if failed:
        if loop_paths.run_git(repo, "ls-remote", "--exit-code", "--heads", "origin", branch)[0] != 2:
            raise CannotCheck(failed)  # stale refs prove nothing: the check could not run
        return None, [NOT_PUSHED]  # origin has no such branch, whatever an old remote-tracking ref says
    if base and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", base) and ".." not in base:
        fetch(repo, f"+refs/heads/{base}:refs/remotes/origin/{base}")  # best effort: the rules say if it is missing
    head = f"refs/remotes/origin/{branch}"
    code, _, _ = loop_paths.run_git(repo, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}")
    return head, ([] if code == 0 else [NOT_PUSHED])
