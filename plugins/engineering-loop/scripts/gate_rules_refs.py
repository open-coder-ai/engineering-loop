"""The loop gate's base, push and pull-request rules: which branch a change goes into, and what is checked before it."""
import fnmatch
import os
import re
import subprocess

import gate_folders
import gate_layout2
import loop_paths
import gate_has_project
import verify_record
from gate_base import CannotCheck, git, head_branch, names, read, secret_paths, secret_refusal, specs_paths
from gate_gitrepo import default_names
from gate_rules_specs import rule_final_pr2

ASK_SECONDS = 10  # how long origin has to say what a branch is at


def base_ref(repo, paths, head="HEAD", item=None):
    """Return (the base branch, the commit where the branch at head left it): the project branch, else the default."""
    if item:
        for ref in (f"refs/remotes/origin/{item['base']}", f"refs/heads/{item['base']}"):
            base = git(repo, "merge-base", head, ref, check=False)
            if base:
                return ref, base.strip()
        raise CannotCheck(f"cannot find the project branch {item['base']} to compare with; fetch it")
    candidates = []
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(paths["settings"]) or "")
    if found:
        candidates += [f"refs/remotes/origin/{found.group(1)}", f"refs/heads/{found.group(1)}"]
    remote_head = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False)
    if remote_head:
        candidates.append(remote_head.strip())  # full names: a local branch named origin/main must not stand for it
    for ref in [*candidates, "refs/remotes/origin/main", "refs/heads/main", "refs/remotes/origin/master",
                "refs/heads/master"]:
        base = git(repo, "merge-base", head, ref, check=False)
        if base:
            return ref, base.strip()
    raise CannotCheck(f"cannot find the default branch to compare with (set 'Default branch' in {paths['settings']})")


def base_commit(repo, paths, head="HEAD", item=None):
    """Return the commit where the branch (at head) left its base: the item's project branch, else the default."""
    return base_ref(repo, paths, head, item)[1]


def rule_no_secret_files(repo, base=None, head="HEAD"):
    """Refuse a secret-named file this commit adds or renames to, or, given a base, that a commit in base..head did."""
    if base is not None:
        log = git(repo, "log", "--format=", "--name-only", "--diff-filter=AR", "-M", "-z", f"{base}..{head}")
        return secret_refusal(secret_paths(names(log)), f"were added by the commits in {base[:7]}..{head[:7]}")
    tip = "HEAD" if git(repo, "rev-parse", "--verify", "--quiet", "HEAD", check=False) else \
        (git(repo, "hash-object", "-t", "tree", "/dev/null") or "").strip()
    flags = ("--name-only", "--diff-filter=AR", "-M", "-z")
    added = set(names(git(repo, "diff", "--cached", *flags))) | set(names(git(repo, "diff", tip, *flags)))
    return secret_refusal(secret_paths(sorted(added)), "would be added by this commit")


def rule_no_loop_files(changed, paths=None):
    """Loop files never enter the production repo: specs, plans, settings and working files live in the specs repo.

    In layout 2 a path is also a loop file when it is a file of a split or a feature of this project, named as the
    project's own split and feature folders are (gate_folders.loop_file with names)."""
    names = gate_layout2.loop_names(paths) if paths and paths.get("layout") == 2 else ((), (), ())
    found = sorted(name for name in changed if gate_folders.loop_file(name, *names))
    if found:
        return [
            f"loop files: {', '.join(found)} must not be in the production repo. "
            "Move them to the specs repo (loop_paths.py show prints where)."
        ]
    return []


def rule_spec_first(folder, number, changed):
    """No code without a spec: the production repo changes only when spec.md and plan.md exist in the specs repo."""
    if not changed:
        return []
    missing = [name for name in ("spec.md", "plan.md") if folder is None or read(os.path.join(folder, name)) is None]
    if missing:
        where = folder or (f"a {number}-[slug] folder in the specs repo" if number.isdigit()
                           else f"the folder of {number} in the specs repo")
        return [f"spec first: the production repo changed but {where} has no {' or '.join(missing)}. Write it first."]
    return []


def rule_verified(repo, folder, changed, merge, rev="HEAD"):
    """Verified: verify.md is well formed, is about this commit (rev), spec and tests, and to merge is all pass."""
    if not changed:
        return []
    if folder is None:
        return ["verified: the spec folder has no verify.md. Run the verify stage first."]
    try:
        return [f"verified: {finding}" for finding in verify_record.findings(folder, repo, merge, not merge, rev)]
    except verify_record.CannotCheck as error:
        raise CannotCheck(str(error)) from error


def rule_pushed(repo, changed, head="HEAD", branch=None):
    """What is merged is what was checked: the branch is pushed and the remote is at the same commit.

    With no branch the checked-out branch is read through its upstream (@{u}). With a branch (loop/[name]) the named
    remote-tracking ref origin/loop/[name] is read, so the answer does not depend on what the clone has checked out;
    head is then the commit that was checked.
    """
    if not changed:
        return []
    ref = "@{u}" if branch is None else f"refs/remotes/origin/{branch}"
    upstream = git(repo, "rev-parse", "--verify", "--quiet", ref, check=False) \
        or asked_origin(repo, branch or head_branch(repo))
    if not upstream:
        return ["remote: the branch has no upstream. Push the branch first; a pull request holds what is pushed."]
    if upstream.strip() != git(repo, "rev-parse", head).strip():
        return [
            "remote: local and remote differ. Push or pull so both are at the commit that was verified, "
            "then check again."
        ]
    return []


def holds_ref(repo, branch):
    """Say whether this clone's fetch rules for origin would keep a remote-tracking ref of the branch."""
    specs = (git(repo, "config", "--get-all", "remote.origin.fetch", check=False) or "").split()
    sources = [spec.lstrip("+").partition(":")[0] for spec in specs if ":" in spec]
    return any(fnmatch.fnmatchcase(f"refs/heads/{branch}", source) for source in sources)


def asked_origin(repo, branch):
    """Return the commit origin holds for the branch, asked of origin itself, only where the clone can never name it
    (a single-branch clone); None when it cannot be told."""
    if not branch or holds_ref(repo, branch) or not git(repo, "remote", "get-url", "origin", check=False):
        return None
    wanted = f"refs/heads/{branch}"
    try:
        done = loop_paths.run_in(repo, ["ls-remote", "origin", wanted], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", check=False, timeout=ASK_SECONDS)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return None
    found = [line.split()[0] for line in done.stdout.splitlines() if line.split()[1:] == [wanted]]
    return found[0] if done.returncode == 0 and len(found) == 1 else None


def default_remote_ref(repo, paths, item=None):
    """Return the base branch's remote-tracking ref (the item's project branch, else the default), or None."""
    if item:
        ref = f"origin/{item['base']}"
        return ref if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}", check=False) else None
    candidates = []
    found = re.search(r"Default branch:\s*\[?([\w./-]+)", read(paths["settings"]) or "")
    if found:
        candidates.append(f"origin/{found.group(1)}")
    remote_head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if remote_head:
        candidates.append(remote_head.strip())
    for ref in [*candidates, "origin/main", "origin/master"]:
        if git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}", check=False):
            return ref
    return None


def rule_base(repo, paths, changed, item=None, head="HEAD"):
    """The branch (at head) holds its base branch as last fetched, so what was verified is what the merge produces."""
    if not changed:
        return []
    ref = default_remote_ref(repo, paths, item)
    if ref is None:
        what = f"the project branch {item['base']}" if item else "the default branch"
        return [f"base: {what} has no remote-tracking ref here. Fetch it, then check again."]
    if git(repo, "merge-base", "--is-ancestor", ref, head, check=False) is None:
        return [
            f"base: {ref} has moved past this branch. Bring the branch up to date with it (a merge commit), "
            "verify again, push, then check again."
        ]
    return []


def named_bases(target):
    """Return the base branches a pull request command names, as a list: one name, several, or none."""
    return [] if target is None else [target] if isinstance(target, str) else list(target)


def rule_item_base(item, target, event):
    """Rule 6: an item's pull request, and its merge, go only into the project branch item.json names."""
    where = f"the project branch {item['base']} (gh pr create --base {item['base']})"
    bases = named_bases(target)
    if not bases:
        return [f"item base: this {event} does not say its base branch; an item's pull request goes into {where}."]
    if len(set(bases)) > 1:
        return [f"item base: the command names its base branch more than once ({', '.join(dict.fromkeys(bases))}). "
                f"Name it once: an item's pull request goes into {where}."]
    if bases[-1] != item["base"]:
        return [f"item base: the pull request's base is {bases[-1]}. An item merges only into {where}, "
                "never into the default branch."]
    return []


def rule_default_merge(repo, target):
    """Rule default-merge: only a person merges into the default branch; a base that is unknown is refused too."""
    bases = named_bases(target)
    if bases and all(base not in default_names(repo) for base in bases):
        return []
    if not bases:
        return ["default-merge: base unknown; only a person merges into the default branch."]
    return [f"default-merge: {', '.join(dict.fromkeys(bases))} is the default branch. Only a person "
            "merges into it; the loop opens the pull request and stops."]


def rule_base_change(item, target, default):
    """Rule 6 for an edit: a loop branch's pull request keeps its item base, or the default branch without one."""
    bases = named_bases(target)
    if not bases:
        return []
    if not item and default is None:
        return ["base: this changes the pull request's base, and the default branch has no remote-tracking ref here. "
                "Fetch it, then try again."]
    kept = item["base"] if item else default
    tag = "item base" if item else "base"
    stays = (f"the project branch {kept}" if item else f"the default branch {kept}")
    if len(set(bases)) > 1:
        return [f"{tag}: the command names its base branch more than once ({', '.join(dict.fromkeys(bases))}). "
                f"A loop branch's pull request stays on {stays}."]
    if bases[-1] != kept:
        return [f"{tag}: this changes the pull request's base to {bases[-1]}. A loop branch's pull request stays "
                f"on {stays}."]
    return []


def project_branch(repo, branch=None):
    """Return the project/ branch the repo is on (or the one named), else None."""
    current = branch or head_branch(repo)
    return current if loop_paths.PROJECT_BRANCH.match(current or "") else None


def rule_final_pr(repo, branch, target):
    """Rule 7: a pull request from a project/ branch into the default branch needs a current project-verify.md."""
    bases = named_bases(target)
    if bases and all(base not in default_names(repo) for base in bases):
        return []
    if specs_paths(repo).get("layout") == 2:
        return rule_final_pr2(repo, specs_paths(repo), branch)
    project_verify = gate_has_project.load("project_verify")
    try:
        found = project_verify.findings(specs_paths(repo)["folder"], repo)
        wrong = project_verify.read_status(specs_paths(repo)["folder"])["branch"] != branch
    except project_verify.CannotCheck as error:
        raise CannotCheck(str(error)) from error
    found = [f"the record is about another branch than {branch}."] * wrong + found
    return [f"final pull request: {line}" for line in found]
