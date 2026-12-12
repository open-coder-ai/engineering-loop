"""The loop gate's rules: what each check reads and when it refuses."""
import approval_chain
import check_backlog
import check_tests_locked
import close_review
import gate_folders
import gate_layout2
import gate_project_wire
import hashlib
import json
import loop_paths
import os
import project_unpark
import project_verify
import re
import subprocess
import verify_record
from gate_base import (
    BRANCH, CannotCheck, committed_file, git, head_branch, item_number, loop_branch, names, read, secret_paths,
    secret_refusal, spec_folder, specs_paths,
)
import gate_confread
from gate_gitrepo import default_names, known


# 'test: 006 T05 tests:' as the build skill templates it, and the older '[001] T01 tests:', '[tag-mgmt] T01 tests:' and
# '006 T05 tests:' (a run begun before the change still resolves), and git's own 'fixup! ' and 'squash! ' of any
# of these.
# The 'tests:' marker stays so that a task commit of type test ('test: 006 T05 title') is not a tests commit.
TESTS_COMMIT = re.compile(
    r"^(?:(?:fixup|squash|amend)! )*(?:test: )?(?:\[[a-z0-9]+(?:-[a-z0-9]+)*\]|\d+) T\d+ tests:")


def commit_message(path):
    """Return the text of a commit-message file (a BOM is dropped), or None when it cannot be opened.

    Bytes that are not UTF-8 raise UnicodeDecodeError, so the gate says "could not check" (exit 2), as it always has.
    """
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError:
        return None


def rule_commit_attribution(message):
    """Refuse a commit message with a co-author trailer naming a model, or a link to an agent session.

    It uses the pull-request text check's matcher, so the two cannot differ. A finding names the line and the rule,
    never the text.
    """
    import pr_text_check  # here, not at the top: its secret scanner imports loop_gate, which imports this module
    lines = (message or "").split("\n")
    rule = pr_text_check.ATTRIBUTION_RULE
    return [f"commit message line {index + 1}: {rule}: a co-author trailer naming a model, or a "
            "link to an agent session, does not belong in a commit message"
            for index in range(len(lines)) if pr_text_check.attribution_hit(pr_text_check.folded(lines, index))]


FIXED = "item.json may not change after reserve"


def working_file(path):
    """Return the bytes of a file, or None when it is not there."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def rule_item_approval(paths, item):
    """The approval item.json holds is the sha256 of the project's approval.json as committed, when there is one."""
    path = os.path.join(paths["folder"], "project", "approval.json")
    committed, working = committed_file(paths["folder"], "project/approval.json"), working_file(path)
    if committed is None and working is None:
        return []
    if committed is None:
        return [f"item approval: {path} is not committed in the specs repo; a person approves and commits it."]
    found = []
    if working != committed:
        found.append(f"item approval: {path} has uncommitted changes. Restore it from the specs repo.")
    if hashlib.sha256(committed).hexdigest() != item["approval"]:
        found.append("item approval: item.json's approval is not the sha256 of the committed project/approval.json. "
                     "The project was approved again, or item.json was changed; park the item.")
    return found


def rule_project_approved(paths):
    """Rule 5: project/approval.json is there and every project file is as it hashed."""
    try:
        found = check_backlog.approval_findings(os.path.join(paths["folder"], "project"))
    except ValueError as error:
        return [f"project approval: {error}."]
    except SystemExit:
        return ["project approval: the project folder or its approval.json cannot be read. Park the item."]
    return [f"project approval: project/{line}. A person approves and commits the folder; park the item."
            for line in found]


def approval_of(folder, label):
    """Return (the committed approval.json's bytes, its approved content, findings) for a layout-2 split or feature."""
    path = os.path.join(folder, "approval.json")
    committed, working = committed_file(folder, "approval.json"), working_file(path)
    if committed is None:
        return None, None, [f"item approval: {label}'s approval.json is not committed in the specs repo; a person "
                            "approves and commits it."]
    found = [f"item approval: {path} has uncommitted changes. Restore it from the specs repo."] \
        if working != committed else []
    return committed, gate_layout2.content_of(committed), found


def rule_item_approval2(folder, item):
    """Rule 5 for layout 2: item.json's split_content and feature_content are the approved content of the committed
    split and feature approval.json (what was approved, not who or when)."""
    found = []
    for scope, where, key in (("the split", os.path.dirname(folder), "split_content"), ("the feature", folder,
                                                                                         "feature_content")):
        _, content, more = approval_of(where, scope)
        found += more
        if content is not None and content != item[key]:
            found.append(f"item approval: item.json's {key} is not the approved content of {scope}'s committed "
                         "approval.json. It was approved again with other content, or item.json was changed; "
                         "park the feature.")
        elif content is None and not more:
            found.append(f"item approval: {scope}'s committed approval.json holds no files map. Park the feature.")
    return found


def rule_project_approved2(folder):
    """Rule 5 for layout 2: the split's documents and the feature's files are as they were approved."""
    found = []
    try:
        found += [f"split approval: {os.path.basename(os.path.dirname(folder))}/{line}. A person approves and commits "
                  "the split; park the feature." for line in check_backlog.approval_findings(os.path.dirname(folder))]
        own = approval_chain.own_spec(folder)  # the run's own spec stage wrote spec.md: that one finding is no refusal
        found += [f"feature approval: {os.path.basename(folder)}/{line}. A person approves and commits the feature; "
                  "park it." for line in check_backlog.feature_approval_findings(folder)
                  if not (own and line == "spec.md was added after approval")]
    except ValueError as error:
        return [f"project approval: {error}."]
    except SystemExit:
        return ["project approval: the split or feature folder or its approval.json cannot be read. Park the feature."]
    return found


def rule_project_lock2(repo, paths, folder, name, changed, head=None, unparked=False):
    """The project tests lock of a layout-2 split: a split that never had a lock and has no feature merged has nothing
    to judge; any other is judged as layout 1 judges its project lock (rule_project_lock), with the split as the
    project folder and the feature's name as `before`. A lock or a status that cannot be read refuses (CannotCheck)."""
    split = os.path.dirname(folder)
    try:
        untouched = gate_layout2.lock_untouched(split, paths["specs"])
    except (OSError, subprocess.SubprocessError) as error:
        raise CannotCheck("the split's tests lock could not be looked up") from error
    if untouched:
        return []
    try:  # a status that cannot be read could hide a merged feature: not judged, so refused
        with open(os.path.join(split, "status.json"), encoding="utf-8") as handle:
            if not isinstance(json.load(handle), dict):
                raise ValueError("not an object")
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        raise CannotCheck(f"the status.json of the split {os.path.basename(split)} cannot be read: {error}") from error
    return rule_project_lock(repo, folder, name, changed, head, unparked)


def read_item2(folder):
    """Return a feature folder's item.json as a dict, None when it has none; a malformed one raises NotSet."""
    path = os.path.join(folder, loop_paths.ITEM)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return gate_layout2.parse_item(handle.read(), path, folder)
    except (OSError, ValueError) as error:
        raise loop_paths.NotSet(f"cannot read {path}: {error}") from error


def project_split(folder):
    """Say whether the split a feature folder sits in is a project split: it holds an approval.json, as committed or
    in the working tree (a single split never has one)."""
    split = os.path.dirname(folder)
    return os.path.exists(os.path.join(split, "approval.json")) or committed_file(split, "approval.json") is not None


def item_of(folder, paths, history=None):
    """Return (item, findings): item mode is decided by the specs repo's history, never by the working file.

    A spec folder is an item when any commit ever added its item.json; the item is the first committed version, and a
    missing file, an edit, a second version or an approval that is not the committed approval.json is a finding.
    """
    if folder is None:
        return None, []
    layout2 = paths.get("layout") == 2
    try:
        if layout2:
            working = read_item2(folder)
        else:
            working = loop_paths.read_item(folder)
        versions = history.items_of(folder) if history is not None else []
        if not versions:
            if layout2 and project_split(folder):
                return None, [f"{FIXED}: {os.path.basename(folder)} has no committed {loop_paths.ITEM}, and its split "
                              "is a project split: the driver writes and commits it before the session starts."]
            if working is None:
                return None, []
            return None, [f"{FIXED}: {os.path.join(folder, loop_paths.ITEM)} was never committed by reserve."]
        text = versions[0].decode("utf-8", "replace")
        first = gate_layout2.parse_item(text, f"the first committed {loop_paths.ITEM}", folder) if layout2 \
            else loop_paths.parse_item(text, f"the first committed {loop_paths.ITEM}")
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error
    path, found = os.path.join(folder, loop_paths.ITEM), []
    now = working_file(path)
    if len(versions) > 1:
        found.append(f"{FIXED}: the specs repo holds {len(versions)} versions of it; the first committed one counts.")
    if now is None:
        found.append(f"{FIXED}: {path} is gone. Restore it from the specs repo.")
    elif now != versions[0]:
        found.append(f"{FIXED}: {path} differs from the first committed version. Restore it from the specs repo.")
    return first, found + (rule_item_approval2(folder, first) if layout2 else rule_item_approval(paths, first))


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


def tests_locks(repo, base, head="HEAD"):
    """Return {file: the last 'test: [nnn] T[nn] tests:' commit on the branch that changed it}."""
    locks = {}
    log = git(repo, "log", "--reverse", "--format=%H%x09%s", f"{base}..{head}")
    for line in log.splitlines():
        commit, _, subject = line.partition("\t")
        if TESTS_COMMIT.match(subject):
            changed = git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", commit)
            locks.update({name: commit for name in names(changed)})
    return locks


def rule_lock_file(repo, folder, against_head, head="HEAD"):
    """Tests stay as they were locked: every file in the spec folder's tests lock still has its recorded content."""
    try:
        _, changed = check_tests_locked.lock_problems(repo, folder, head if against_head else None)
    except SystemExit as error:
        raise CannotCheck(f"{check_tests_locked.lock_path(folder)} is not a tests lock written by 'lock'") from error
    return [
        f"tests locked: {name} {why}. Restore it; a locked test changes only through "
        "check_tests_locked.py lock with --reason and --approved-by (reviewer-agent, security-reviewer-agent, "
        "verifier-agent or person:[name]), and then verification is run again."
        for name, why in sorted(changed.items())
    ]


def has_lock(folder):
    """Say whether the spec folder keeps a tests lock."""
    return folder is not None and os.path.exists(check_tests_locked.lock_path(folder))


def foreign_merge(repo, parents, tip):
    """Say whether a merge has a parent beyond the first that the run's base branch (tip) does not hold."""
    return tip is None or any(git(repo, "merge-base", "--is-ancestor", parent, tip, check=False) is None
                              for parent in parents[1:])


def merging(repo, tip):
    """Return the commits of a merge in progress when the run's base branch holds them all, else []."""
    path = git(repo, "rev-parse", "--git-path", "MERGE_HEAD", check=False)
    heads = (working_file(os.path.join(repo, path.strip())) or b"").decode("ascii", "replace").split() if path else []
    return [] if foreign_merge(repo, ["", *heads], tip) else heads


def blob_of(repo, spec):
    """Return the object id of a 'commit:path' (or 'tree:path') version, "" when the path is not there."""
    return (git(repo, "rev-parse", "-q", "--verify", spec, check=False) or "").strip()


def automatic_tree(repo, first, other):
    """Return the tree git's own merge of two commits makes (conflicted paths hold markers), None when git cannot."""
    merged = loop_paths.asked_git(repo, "merge-tree", "--write-tree", "--no-messages", first, other)
    return merged.stdout.split()[0] if merged.returncode in (0, 1) and merged.stdout.split() else None


def hand_edited(repo, name, mine, parents):
    """Say whether a merge's version of a path (object id mine) is no parent's and not the automatic merge's.

    A path equal to a parent's version is that parent's change; one equal to git's own merge is no one's edit. What is
    left is a resolution or an edit made in the merge, judged like a commit of the run."""
    if mine in {blob_of(repo, f"{parent}:{name}") for parent in parents}:
        return False
    tree = automatic_tree(repo, *parents) if len(parents) == 2 else None
    return not tree or blob_of(repo, f"{tree}:{name}") != mine


def edited_by_run(repo, commit, head, name, tip):
    """Say whether a commit on the branch's own line changed the file since the tests commit.

    A merge counts when a parent beyond the first is not in the run's base branch (tip), and when it holds a version
    of the file that is no parent's and not git's own merge of them (hand_edited); a plain merge of the base does
    not."""
    log = git(repo, "log", "--first-parent", "--format=%H %P", f"{commit}..{head}", "--", f":(literal){name}")
    for line in log.splitlines():
        merge, *parents = line.split()
        if len(parents) < 2 or foreign_merge(repo, parents, tip) or hand_edited(
                repo, name, blob_of(repo, f"{merge}:{name}"), parents):
            return True
    return False


def rule_tests_locked(repo, base, against_head, head="HEAD", tip=None, merge=()):
    """Without a tests lock: a file from a tests commit must still match that commit.

    With merge (the commits of a merge of the base branch in progress), a file counts only if the work tree holds a
    version of it that no parent has and git's own merge does not make."""
    findings = []
    for name, commit in sorted(tests_locks(repo, base, head).items()):
        revisions = [commit, head] if against_head else [commit]
        if against_head and not edited_by_run(repo, commit, head, name, tip):
            continue  # only a merge of the base branch changed it
        if merge and not hand_edited(repo, name, (git(repo, "hash-object", "--", name, check=False) or "").strip(),
                                     ["HEAD", *merge]):
            continue  # the merge in progress brings it in
        if names(git(repo, "diff", "--name-only", "--no-renames", "-z", *revisions, "--", f":(literal){name}")):
            findings.append(
                f"tests locked: {name} differs from the tests commit {commit[:7]} that locked it. "
                "Restore it; a test changes only in a new 'test: [nnn] T[nn] tests: ...' commit."
            )
    return findings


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


def rule_verified(repo, folder, changed, merge):
    """Verified: verify.md is well formed, is about this commit, spec and tests, and to merge is all pass."""
    if not changed:
        return []
    if folder is None:
        return ["verified: the spec folder has no verify.md. Run the verify stage first."]
    try:
        return [f"verified: {finding}" for finding in verify_record.findings(folder, repo, merge, not merge)]
    except verify_record.CannotCheck as error:
        raise CannotCheck(str(error)) from error


def rule_pushed(repo, changed):
    """What is merged is what was checked: the branch has an upstream and it is at the same commit."""
    if not changed:
        return []
    upstream = git(repo, "rev-parse", "--verify", "--quiet", "@{u}", check=False)
    if not upstream:
        return ["remote: the branch has no upstream. Push the branch first; a pull request holds what is pushed."]
    if upstream.strip() != git(repo, "rev-parse", "HEAD").strip():
        return [
            "remote: local and remote differ. Push or pull so both are at the commit that was verified, "
            "then check again."
        ]
    return []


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


def rule_base(repo, paths, changed, item=None):
    """The branch holds its base branch as last fetched, so what was verified is what the merge produces."""
    if not changed:
        return []
    ref = default_remote_ref(repo, paths, item)
    if ref is None:
        what = f"the project branch {item['base']}" if item else "the default branch"
        return [f"base: {what} has no remote-tracking ref here. Fetch it, then check again."]
    if git(repo, "merge-base", "--is-ancestor", ref, "HEAD", check=False) is None:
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


def rule_specs_recorded(paths, folder):
    """The record is complete before merge: the spec folder, but for .run/ and result.json, is committed.

    An untracked file an interrupted write left (loop_md.write_atomic's .write-*.tmp, keep_run_log's .tmp-keep-*; by
    its whole name) is named for removal, not committed.
    """
    if folder is None:
        return []
    working = os.path.join(folder, ".run")
    result = os.path.join(folder, "result.json")
    pending = git(paths["specs"], "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames", "--",
                  folder, f":(exclude){working}", f":(exclude){result}")
    entries = names(pending)
    strays = [entry[3:] for entry in entries if entry.startswith("?? ")
              and re.fullmatch(r"\.(?:write-[A-Za-z0-9_]+\.tmp|tmp-keep-[A-Za-z0-9_]+)", entry[3:].rsplit("/", 1)[-1])]
    findings = []
    if len(strays) < len(entries):
        findings.append(f"specs repo: {folder} has changes that are not committed. Commit them in the specs repo.")
    if strays:
        shown = ", ".join(map(json.dumps, strays))
        findings.append(f"specs repo: {folder} holds {shown}, left by an interrupted write. It is not part of the "
                        "record: remove it, and do not commit it.")
    return findings


def rule_lock_kept(folder, history=None, unreadable=True, repo=None):
    """A tests lock that was committed in the specs repo cannot be removed or emptied, or have a version unreadable."""
    if folder is None:
        return []
    try:
        dropped = check_tests_locked.dropped_from_lock(folder, history, unreadable, repo)
    except SystemExit as error:
        raise CannotCheck(f"{check_tests_locked.lock_path(folder)} is not a tests lock written by 'lock'") from error
    return [
        f"tests locked: {entry}. A committed tests lock is never removed, emptied or edited by hand; restore it "
        "from the specs repo, and change a locked test only through check_tests_locked.py lock."
        for entry in dropped
    ]


def rule_project_lock(repo, folder, number, changed, head=None, unparked=False):
    """Rule 1 over the project lock: earlier items' locked tests are as locked, and this change does not edit one.

    A correction recorded in a spec folder's lock is never accepted here, whoever it names as approver: the driver
    parks any change to a project-locked test, so the gate agrees and a person corrects it outside an item run. The one
    exception, with unparked (a merge, push or pull request check, never a commit): a person ran
    `project_run.py unpark` for this item's head commit and its tests lock as committed now.

    A changed file whose content is a hash the project lock itself holds for it is no edit (at a commit the staged blob
    and the working-tree bytes both): the catch-up merge that brings in an earlier item's exact test, conflicted or not.
    """
    project_dir = check_tests_locked.project_dir_of(folder)
    try:
        data, bad = check_tests_locked.project_lock(project_dir)
        if bad:
            return [f"tests locked: {bad}."]
        found = check_tests_locked.project_lock_problems(repo, project_dir, head, number)
    except (OSError, subprocess.SubprocessError, SystemExit) as error:
        raise CannotCheck("the project tests lock could not be checked") from error
    held = check_tests_locked.locked_files(data)
    if head is None:  # a commit: the index is committed, whatever the working tree says now (git add, then restore)
        changed = set(changed) | set(names(git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z", "HEAD")))
    edits = [name for name in sorted(changed) if name in held]
    try:  # a file whose content is one the project lock holds for it was not edited: a conflicted catch-up merge
        same = check_tests_locked.content_as_locked(repo, data, edits, head)
    except (OSError, subprocess.SubprocessError, check_tests_locked.HistoryUnreadable) as error:
        raise CannotCheck("the project tests lock could not be checked") from error
    edits = [name for name in edits if name not in same]
    commit = (git(repo, "rev-parse", head or "HEAD", check=False) or "").strip() if edits and unparked else ""
    if commit and project_unpark.accepted(folder, commit):
        edits = project_unpark.uncovered(folder, commit, edits, repo)  # only what the accepted lock approves
    return [f"tests locked: {line}." for line in found] + [
        f"tests locked: {name} is a test an earlier item locked in the project lock, and this change edits it. "
        "Restore it; a person corrects it outside an item run, and the item is parked."
        for name in edits]


def project_branch(repo, branch=None):
    """Return the project/ branch the repo is on (or the one named), else None."""
    current = branch or head_branch(repo)
    return current if loop_paths.PROJECT_BRANCH.match(current or "") else None


def rule_final_pr2(repo, paths, branch):
    """Rule 7 for layout 2: a pull request from project/[split] needs a current [split]/project-verify.md, judged by
    project_verify on the split's folder, and about this branch."""
    split = os.path.join(paths["folder"], branch.split("/", 1)[1])
    if not os.path.isfile(os.path.join(split, loop_paths.SPLIT_FILE)):
        return [f"final pull request: {branch} is the branch of no split of this project ({split} has no split.md)."]
    try:
        found = project_verify.findings(split, repo)
        wrong = project_verify.read_status(split)["branch"] != branch
    except project_verify.CannotCheck as error:
        raise CannotCheck(str(error)) from error
    found = [f"the record is about another branch than {branch}."] * wrong + found
    return [f"final pull request: {line}" for line in found]


def rule_final_pr(repo, branch, target):
    """Rule 7: a pull request from a project/ branch into the default branch needs a current project-verify.md."""
    bases = named_bases(target)
    if bases and all(base not in default_names(repo) for base in bases):
        return []
    if specs_paths(repo).get("layout") == 2:
        return rule_final_pr2(repo, specs_paths(repo), branch)
    try:
        found = project_verify.findings(specs_paths(repo)["folder"], repo)
        wrong = project_verify.read_status(specs_paths(repo)["folder"])["branch"] != branch
    except project_verify.CannotCheck as error:
        raise CannotCheck(str(error)) from error
    found = [f"the record is about another branch than {branch}."] * wrong + found
    return [f"final pull request: {line}" for line in found]


def check(repo, event, command="", tests_commit=False, asked=False, message_known=True, head="HEAD", branch=None,
          target=None, agent=False):
    """Return the findings for an event; off a loop branch none, unless a pull request or merge check was asked for.

    A push check may judge any commit (head) as the named branch, so what is pushed is judged, not what is checked out.
    In project mode (an item.json in the spec folder) the base is the project branch and a pull request or merge is
    judged by its base branch, target: the name, a function that returns it when asked, or None when it is unknown.
    With agent (a command the hook judges), an item opens no pull request (rule 6): the step merges it.
    """
    read_back = gate_confread.findings(repo, known, tree=True)
    if read_back:
        return read_back
    named = BRANCH.match(branch or "")
    name = loop_branch(repo) if branch is None else named.group(1) if named else None
    legacy = loop_paths.SPEC_FOLDER.match(name or "")
    number = legacy.group(1) if legacy else name
    if name is None:
        final = project_branch(repo, branch) if event == "pr" and known(repo) else None
        if final:
            return rule_final_pr(repo, final, target() if callable(target) else target)
        if asked and event in ("pr", "merge"):
            raise CannotCheck("not on a loop branch: nothing was checked")
        return []
    paths = specs_paths(repo)
    folder = spec_folder(paths, name)
    try:
        history = check_tests_locked.history_of(folder) if folder else None
    except check_tests_locked.HistoryUnreadable as error:
        raise CannotCheck(str(error)) from error
    item, fixed = item_of(folder, paths, history)
    layout2 = paths.get("layout") == 2
    if item:
        fixed += rule_project_approved2(folder) if layout2 else rule_project_approved(paths)
    if event == "base":
        ref = default_remote_ref(repo, paths)
        return fixed + rule_base_change(item, target, ref.split("/", 1)[1] if ref else None)
    tip, base = base_ref(repo, paths, head, item)
    if event == "commit":
        pending = names(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
        pending += names(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
        findings = fixed + rule_no_loop_files(pending, paths) + rule_spec_first(folder, number, pending)
        findings += rule_no_secret_files(repo)
        findings += rule_lock_kept(folder, history, repo=repo)
        if item:
            findings += rule_project_lock2(repo, paths, folder, name, pending) if layout2 \
                else rule_project_lock(repo, folder, item_number(name), pending)
        if has_lock(folder):
            findings += rule_lock_file(repo, folder, against_head=False)
        elif message_known and not (tests_commit or TESTS_COMMIT.match(command.lstrip().partition("\n")[0])):
            findings += rule_tests_locked(repo, base, against_head=False, merge=merging(repo, tip))
        return findings
    changed = names(git(repo, "diff", "--name-only", "--no-renames", "-z", base, head))
    findings = fixed + rule_lock_kept(folder, history, repo=repo)
    findings += (rule_lock_file(repo, folder, True, head) if has_lock(folder)
                 else rule_tests_locked(repo, base, True, head, tip))
    findings += rule_no_loop_files(changed, paths)
    findings += rule_no_secret_files(repo, base, head)
    findings += rule_spec_first(folder, number, changed)
    if item:
        findings += rule_project_lock2(repo, paths, folder, name, changed, head, True) if layout2 \
            else rule_project_lock(repo, folder, item_number(name), changed, head, unparked=True)
    if event == "push":
        return findings
    if event == "merge" and not item:
        findings += rule_default_merge(repo, target() if callable(target) else target)
    if item:
        findings += rule_item_base(item, target() if callable(target) else target, event)
        findings += [gate_project_wire.ITEM_PR.format(base=item["base"])] if agent and event == "pr" else []
    findings += rule_verified(repo, folder, changed, merge=event == "merge")
    if event == "pr" and not item and changed and folder:  # a standalone run's close security review (close_review.py)
        try:
            findings += close_review.pr_findings(folder, git(repo, "rev-parse", head).strip().lower())
        except (OSError, ValueError, SystemExit) as error:
            raise CannotCheck("the close security review could not be read") from error
    findings += rule_pushed(repo, changed)
    if event == "merge":
        findings += rule_base(repo, paths, changed, item) + rule_specs_recorded(paths, folder)
    return findings


def deny(reason):
    """Print the refusal in the form Claude Code and Copilot read from a pre-tool hook."""
    decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))
