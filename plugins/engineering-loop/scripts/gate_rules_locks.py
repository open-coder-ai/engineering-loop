"""The loop gate's tests-lock rules: tests stay as they were locked, by a tests commit or a committed lock."""
import os
import re
import subprocess
import sys

import check_tests_locked
import loop_paths
import gate_has_project
import lean_record
import records_looked
import records_place
import records_step
import records_witness
from gate_base import CannotCheck, git, names
from gate_rules_lean import asked


# 'test: 006 T05 tests:' as the build skill templates it, and the older '[001] T01 tests:', '[tag-mgmt] T01 tests:' and
# '006 T05 tests:' (a run begun before the change still resolves), and git's own 'fixup! ' and 'squash! ' of any
# of these.
# The 'tests:' marker stays so that a task commit of type test ('test: 006 T05 title') is not a tests commit.
TESTS_COMMIT = re.compile(
    r"^(?:(?:fixup|squash|amend)! )*(?:test: )?(?:\[[a-z0-9]+(?:-[a-z0-9]+)*\]|\d+) T\d+ tests:")


def small_here(inside, name):
    """Say whether the run of this name is a small one, by the record in the loop's home alone: nothing that lies in the
    project can make a full run pass for one."""
    top = os.path.realpath(inside) + os.sep
    return any(folder.startswith(top) and os.path.basename(folder) == name for folder in asked(lean_record.runs))


def records_first(repo, hook, name=""):
    """Hold the records inside the project against the copy in the loop's home before a rule reads one, so that a lock
    that was deleted or changed is never read as no lock or as another. A copy that can't vouch is a refusal; for a
    small run (`name`), which goes by the loop's home alone, it is only said. `hook`: a hook that lets a command pass
    says nothing, so what was put back is said by the next step."""
    came = said = ""
    try:
        inside = records_of(repo)
        came = records_step.settled(inside) if inside else ""
        said = records_witness.held(loop_paths.home(), inside, later=hook) if inside else ""
    except (loop_paths.NotSet, OSError, subprocess.SubprocessError) as error:
        if not (isinstance(error, records_witness.Unvouched) and small_here(inside, name)):
            raise CannotCheck(str(error)) from error
        said = f"This small run goes on. {str(error)[:1].upper()}{str(error)[1:]}"
    except SystemExit as error:  # another step holds the loop's own record, so a moved project can't be settled
        raise CannotCheck("the loop's record of this project's place is in use") from error
    for line in filter(None, (came, said) if not hook else ()):
        print(line, file=sys.stderr)


def records_of(repo):
    """Return the records folder inside the project of a repo, there or not, '' outside a repository."""
    root = loop_paths.production_root(repo)
    return os.path.join(records_place.main_root(root), records_place.FOLDER) if root else ""


def lay_still(repo):
    """Say whether nothing in the records inside the project was written while a rule read them. The locks, approvals
    and logs are judged from the bytes the look returned; this holds for everything else a rule opens."""
    inside = records_of(repo)
    return not inside or records_looked.still(inside)


def working_file(path):
    """Return the bytes of a file, or None when it is not there."""
    try:
        with records_looked.raw(path) as handle:
            return handle.read()
    except OSError:
        return None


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


def rule_lock_file(repo, folder, against_head, head="HEAD", staged=False):
    """Tests stay as they were locked: every file in the spec folder's tests lock still has its recorded content.

    At a commit, staged says the commit holds the index (a plain git commit): the index is read, not the work tree."""
    try:
        _, changed = check_tests_locked.lock_problems(repo, folder, head if against_head else None, staged=staged)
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
    return folder is not None and records_looked.there(check_tests_locked.lock_path(folder))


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


def rule_tests_locked(repo, base, against_head, head="HEAD", tip=None, merge=(), staged=False):
    """Without a tests lock: a file from a tests commit must still match that commit.

    With staged (a commit that takes the index) the index is read, not the work tree.

    With merge (the commits of a merge of the base branch in progress), a file counts only if the work tree holds a
    version of it that no parent has and git's own merge does not make."""
    findings = []
    for name, commit in sorted(tests_locks(repo, base, head).items()):
        revisions = [commit, head] if against_head else [commit]
        if against_head and not edited_by_run(repo, commit, head, name, tip):
            continue  # only a merge of the base branch changed it
        mine = blob_of(repo, f":0:{name}") if staged else (
            git(repo, "hash-object", "--", name, check=False) or "").strip()
        if merge and not hand_edited(repo, name, mine, ["HEAD", *merge]):
            continue  # the merge in progress brings it in
        cached = ["--cached"] if staged and not against_head else []
        diff = git(repo, "diff", *cached, "--name-only", "--no-renames", "-z", *revisions, "--", f":(literal){name}")
        if names(diff):
            findings.append(
                f"tests locked: {name} differs from the tests commit {commit[:7]} that locked it. "
                "Restore it; a test changes only in a new 'test: [nnn] T[nn] tests: ...' commit."
            )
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
        if git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD", check=False):  # a merge's commit also drops what
            changed |= set(names(git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z", "MERGE_HEAD",
                                     check=False) or ""))  # the other parent holds, which HEAD may not
    edits = [name for name in sorted(changed) if name in held]
    try:  # a file whose content is one the project lock holds for it was not edited: a conflicted catch-up merge
        same = check_tests_locked.content_as_locked(repo, data, edits, head)
    except (OSError, subprocess.SubprocessError, check_tests_locked.HistoryUnreadable) as error:
        raise CannotCheck("the project tests lock could not be checked") from error
    edits = [name for name in edits if name not in same]
    commit = (git(repo, "rev-parse", head or "HEAD", check=False) or "").strip() if edits and unparked else ""
    project_unpark = gate_has_project.load("project_unpark") if commit else None
    if commit and project_unpark.accepted(folder, commit):
        edits = project_unpark.uncovered(folder, commit, edits, repo)  # only what the accepted lock approves
    return [f"tests locked: {line}." for line in found] + [
        f"tests locked: {name} is a test an earlier item locked in the project lock, and this change edits it. "
        "Restore it; a person corrects it outside an item run, and the item is parked."
        for name in edits]
