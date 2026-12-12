"""What a pre-push hook checks: the loop branches a push sends (H5 split of loop_gate.py)."""
import re

from gate_base import BRANCH, ZEROS, git, head_branch
from gate_gitrepo import default_names
from gate_rules import check


def pushed_branches(repo, text):
    """Return (loop branch or None, commit, local branch, remote branch) for each line of a pre-push hook's input.

    HEAD and @ as a local ref are the branch checked out; deletions are left out.
    """
    found, current = [], None
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or ZEROS.match(parts[1]):
            continue
        if parts[0] in ("HEAD", "@") and current is None:
            current = head_branch(repo) or ""
        local = current if parts[0] in ("HEAD", "@") else re.sub(r"^refs/heads/", "", parts[0])
        remote = re.sub(r"^refs/heads/", "", parts[2])
        branch = next((name for name in (remote, local) if BRANCH.match(name or "")), None)
        found.append((branch, parts[1], local, remote))
    return found


def check_push(repo, lines):
    """Return the findings for every loop branch a push sends, each judged at the commit it sends."""
    findings = []
    for branch, commit, local, remote in pushed_branches(repo, lines):
        if BRANCH.match(local or "") and remote in default_names(repo):
            findings.append(f"{local}: a loop branch is pushed onto the default branch {remote}. It reaches the "
                            "default branch only through a pull request that is merged.")
        elif branch and git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}", check=False):
            findings += [f"{branch}: {finding}" for finding in check(repo, "push", head=commit, branch=branch)]
    return findings
