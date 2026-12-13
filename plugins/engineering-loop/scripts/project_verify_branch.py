"""The git side of the record check's delivery order (FM-4g1 moved line_problems out of project_verify.py): whether
each delivered tip of the project branch holds the one before it.
"""
from project_verify_base import run_git


def line_problems(kept, order, repo, branch):
    """Return a finding for each pair of delivered commits, adjacent in branch order, where neither holds the other.

    Sorted parents first, the commits are in one line exactly when each holds the one before it, so this takes one
    git call per item, not one per pair.
    """
    names = sorted(kept, key=lambda name: order[kept[name]], reverse=True)
    return [f"item table: the commits of {one} and {other} are not in one line on {branch}; the driver "
            "fast-forwards the branch, so each delivered tip contains the one before."
            for one, other in zip(names, names[1:])
            if run_git(repo, "merge-base", "--is-ancestor", kept[one], kept[other])[0] != 0]
