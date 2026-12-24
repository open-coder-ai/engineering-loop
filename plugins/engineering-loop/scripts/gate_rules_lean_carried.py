"""A lean run's commits are judged by its rules on whatever branch they are pushed from or asked to be merged from."""
import os

import lean_record
from gate_base import BRANCH, git, head_branch, specs_paths
from gate_gitrepo import known
from gate_rules_lean import asked, rule_lean_limit, rule_lean_pr, rule_lean_push, tree_of
from gate_rules_refs import base_ref
from loop_md import clean_text


def listed(repo, *args):
    """Return the lines a git command prints, or [] when it fails."""
    return (git(repo, *args, check=False) or "").split("\n")


def makers(repo, root, base, head, carried):
    """Return {run folder: the carried commits it made}: the run that began first claims a commit, and a
    copy of its patch (cherry-picked, rebased) counts as the commit."""
    claimed = {}
    for folder, record in sorted(lean_record.runs().items(), key=lambda run: run[1].get("at", 0)):
        ref = "refs/heads/loop/" + os.path.basename(folder)
        if not folder.startswith(root) or git(repo, "rev-parse", "--verify", "--quiet", ref, check=False) is None:
            continue
        made = carried & set(listed(repo, "rev-list", f"{record['base']}..{ref}"))
        copied = {line[2:] for line in listed(repo, "cherry", ref, head, base) if line.startswith("- ")}
        for commit in made | (carried & copied):
            claimed.setdefault(commit, folder)
    return {run: {commit for commit, by in claimed.items() if by == run} for run in sorted(set(claimed.values()))}


def failed_step(folder):
    """Say whether the run ended with a step that failed: CI, a lint the change turned red, or a point not done."""
    import lean_facts  # here: it is read only where a lean run is judged

    facts = lean_record.get(folder, "facts") or {}
    lint = facts.get("lint", {})
    red = lint.get("state") == "fail" and lint.get("why") != lean_facts.RED_BEFORE
    return (lean_record.get(folder, "pr") or {}).get("ci") == "failed" or red \
        or any(point.get("state") == "not-done" for point in facts.get("points", []))


def finished(repo, paths, folder, made):
    """Say whether the run is over and green, and what is carried of it lies within the head it ended on: the commits
    on top are nobody's run."""
    over = (lean_record.get(folder, "pr") or {}).get("over")
    record = lean_record.entry(folder)
    ref = "refs/heads/loop/" + os.path.basename(folder)
    checked = next((commit for commit in listed(repo, "rev-list", f"{record['base']}..{ref}")
                    if commit and tree_of(repo, commit) == over), None) if over else None
    if not checked or failed_step(folder) or made - set(listed(repo, "rev-list", f"{record['base']}..{checked}")):
        return False
    base = base_ref(repo, paths, checked)[1]
    return not (rule_lean_push(repo, folder, base, checked) or rule_lean_pr(repo, folder, checked))


def rule_lean_carried(repo, event, head, branch, agent):
    """Refuse a push or pull request of another branch that holds a lean run's commits which are not on the default
    branch: a push passes only as the run's own would, a pull request is opened from the run's branch."""
    def check():
        if not lean_record.runs() or not known(repo):
            return []
        paths = specs_paths(repo)
        if git(repo, "rev-parse", "--verify", "--quiet", head + "^{commit}", check=False) is None:
            return []
        base = base_ref(repo, paths, head)[1]
        carried = set(listed(repo, "rev-list", f"{base}..{head}")) - {""}
        if not carried:
            return []
        named = BRANCH.match(branch or head_branch(repo))
        found = []
        for folder, made in makers(repo, os.path.realpath(paths["folder"]) + os.sep, base, head, carried).items():
            run = os.path.basename(folder)
            if named and named.group(1) == run:
                continue  # the run's own branch: its rules are already asked
            why = rule_lean_limit(folder, event, agent)
            if not finished(repo, paths, folder, made):
                why += rule_lean_push(repo, folder, base, head) if event == "push" else [
                    "lean: its pull request is opened from its own branch with the printed line"]
            found += [f"lean: this holds commits of the run {clean_text(run)}, so that run's rules hold ({one[6:]}). "
                      f"Go on with the run on loop/{clean_text(run)} (`lean_step.py next {clean_text(run)}`), or the "
                      "person does it in their own terminal." for one in why]
        return found
    return asked(check)
