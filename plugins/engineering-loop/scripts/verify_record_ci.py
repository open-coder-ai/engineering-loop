"""The ci command: judge a record from a specs checkout and a production clone against a commit."""
import contextlib
import io
import os
import subprocess

import check_tests_locked
import loop_paths
import records_looked
from verify_record_base import (BRANCH_NAME, FULL_COMMIT, HISTORY_NOTE, MOVED_NOTE, CannotCheck, CannotJudge, claim_of,
                                clean, refuse_unsafe, summary)
from verify_record_form import problems
from verify_record_git import default_branch, head, tracked
from verify_record_stale import not_all_pass, stale


def ci_spec_folder(args, specs):
    """Return the spec folder the CI arguments name: given directly, or found from the branch and production key."""
    if args.spec_folder:
        parts = args.spec_folder.replace("\\", "/").split("/")
        found = os.path.join(specs, *parts)
        inside = not os.path.isabs(args.spec_folder) and ".." not in parts
        links = any(os.path.islink(os.path.join(specs, *parts[:count])) for count in range(1, len(parts) + 1))
        if inside and not links and os.path.isdir(found) and os.path.realpath(found).startswith(
                os.path.realpath(specs) + os.sep):
            return found
        raise CannotJudge("spec folder not found")
    named = BRANCH_NAME.fullmatch(args.branch)
    if named is None:
        under = ": it is under loop/ but not a valid name, so nothing is judged"
        why = under if args.branch[:5] == "loop/" else ""
        raise CannotJudge("the branch is not loop/[feature] or loop/NNN-slug" + why)
    key = args.production_key.strip().lower()
    projects = []
    for name in sorted(os.listdir(specs)):
        folder = os.path.join(specs, name)
        if name.startswith(".") or os.path.islink(folder) or not os.path.isdir(folder):
            continue
        claim = claim_of(folder)
        if claim and claim.lower() == key:
            projects.append(folder)
    if len(projects) != 1:
        raise CannotJudge(f"{len(projects)} project folders hold the production key, not one")
    found = os.path.join(projects[0], named.group(1))
    if not os.path.isdir(found):  # not a layout-1 spec folder: a layout-2 feature folder inside a split
        try:
            found = loop_paths.feature_dir({"folder": projects[0]}, named.group(1)) or found
        except loop_paths.NotSet as error:
            raise CannotJudge(str(error)) from error
    if not os.path.isdir(found) or os.path.islink(found):
        raise CannotJudge("no spec folder is named by the branch")
    return found


def ci_findings(folder, production, commit, merge, history=None):
    """Return the findings, prefixed as the local checks do, and three notes: no lock history, changed, unreadable."""
    import loop_gate

    for name in ("spec.md", "verify.md", "tests-lock.json"):
        refuse_unsafe(os.path.join(folder, name))
    found = [f"verified: {item}" for item in problems(folder, production, commit)]
    if not found:
        found = [f"verified: {item}" for item in stale(folder, production, commit)]
        found += [f"verified: {item}" for item in not_all_pass(folder, cannot_tell=not merge)]
    try:
        if history is None:
            history = check_tests_locked.history_of(folder)
        with contextlib.redirect_stderr(io.StringIO()):
            _, changed = check_tests_locked.lock_problems(production, folder, commit)
        found += [
            f"tests locked: {name} {why} at commit {commit[:12]}. Restore it; a locked test "
            "changes only through check_tests_locked.py lock with --reason and --approved-by."
            for name, why in sorted(changed.items())
        ]
        locks = check_tests_locked.committed_locks(folder, history) if history else []
        lost = loop_gate.rule_lock_kept(folder, history, unreadable=False)
        found += lost
        moved = bool(lost or check_tests_locked.changed_in_history(folder, locks))
        cannot = history is not None and history.unreadable_in(os.path.basename(os.path.abspath(folder)))
    except check_tests_locked.HistoryUnreadable as error:
        raise CannotJudge(str(error)) from error
    except (SystemExit, loop_gate.CannotCheck) as error:
        raise CannotJudge("tests-lock.json is not a valid tests lock") from error
    if moved and merge:
        found.append("tests locked: a locked test changed after it was locked; a person must look")
    if cannot and merge:
        found.append(f"tests locked: {check_tests_locked.LOCK_UNREADABLE}; a person must look")
    found += loop_gate.rule_no_loop_files(tracked(production, commit))
    try:
        project = os.path.dirname(os.path.abspath(folder))
        paths = {"folder": project, "settings": os.path.join(project, loop_paths.SETTINGS)}
        item = loop_gate.item_of(folder, paths, history)[0]
        found += loop_gate.rule_no_secret_files(production, loop_gate.base_commit(production, paths, commit, item),
                                                commit)
    except loop_gate.CannotCheck as error:
        raise CannotJudge(f"the secret-name check cannot run (fetch the default branch): {error}") from error
    kept = records_looked.there(check_tests_locked.lock_path(folder))
    return found, kept and (history is None or history.shallow or not locks), moved and not merge, cannot and not merge


def ci(args):
    """Judge a record from two plain checkouts against a commit; print the findings, then one summary line."""
    specs, production = os.path.abspath(args.specs), os.path.abspath(args.production)
    hidden = [(name, path) for name, base in (("specs", specs), ("production", production))
              for path in {base, os.path.realpath(base)}]
    try:
        if bool(args.spec_folder) == bool(args.branch) or (args.branch and not args.production_key):
            raise CannotJudge("give --spec-folder, or --branch with --production-key")
        if not FULL_COMMIT.fullmatch(args.head):
            raise CannotJudge("--head is not a full 40-character commit")
        if not os.path.isdir(specs) or not os.path.isdir(production):
            raise CannotJudge("a checkout was not found")
        commit = args.head.lower()
        try:
            known = head(production, commit)
        except CannotCheck as error:
            raise CannotJudge("the commit is not in the production repo") from error
        if known != commit:
            raise CannotJudge("the commit is not in the production repo")
        folder = ci_spec_folder(args, specs)
        found, no_history, moved, cannot = ci_findings(folder, production, commit, args.merge)
        extra, branch_notes = default_branch(folder) if args.merge else ([], [])
        found += extra
    except CannotJudge as error:
        print(summary("could not judge:", str(error)))
        return 2
    except subprocess.TimeoutExpired:
        print(summary("could not judge:", "git timed out"))
        return 2
    lines = [clean(item, hidden) for item in found]
    for line in lines:
        print(line)
    note = f"; {HISTORY_NOTE}" if no_history else ""
    if no_history:
        print(f"engineering-loop: note: {HISTORY_NOTE}")
    for branch_note in branch_notes:
        print(f"engineering-loop: note: {branch_note}")
    if lines:
        print(summary("not verified:", f"{len(lines)} finding(s){note}; first: {lines[0]}"))
        return 1
    notes = [text for text, said in ((HISTORY_NOTE, no_history), (MOVED_NOTE, moved),
                                     (check_tests_locked.LOCK_UNREADABLE, cannot)) if said]
    notes += [note.partition(" (")[0] for note in branch_notes]
    print(summary("verified", f"({'; '.join(notes)})" if notes else ""))
    return 0
