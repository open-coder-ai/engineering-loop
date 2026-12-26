"""The verify-lock command of check_tests_locked.py and the project lock's checks (H5 split, moved unchanged)."""
import gate_has_project
import os
import re
import loop_paths
import records_looked
from check_tests_locked_approved import accepted_hashes, approved_corrections
from check_tests_locked_files import HistoryUnreadable, UnreadableLock
from check_tests_locked_git import digest_at, digests
from check_tests_locked_lockread import (DIFFERS, committed_lock, dropped_from_lock, lock_problems, project_lock)
from check_tests_locked_history import history_of
from check_tests_locked_parse import feature_of, item_of, lock_path, locked_files, project_dir_of, split_of
from check_tests_locked_reach import held_content, not_yet_here, reached, tips_of
from loop_md import stop

on_project, on_snapshot = gate_has_project.parts("check_tests_locked_project", "check_tests_locked_snapshot")
__getattr__ = gate_has_project.reexports(__name__)

def verify_spec_lock(args):
    """Compare every file the spec folder's lock holds with the working tree or a commit; exit 1 when any differs."""
    if args.folder:
        dropped = dropped_from_lock(args.spec_dir, history=on_snapshot.folder_history(args), repo=None,
                                    kept="in an earlier snapshot")
    else:
        dropped = dropped_from_lock(args.spec_dir, repo=args.repo)
    if dropped:
        print(f"tests locked: THE LOCK WAS CHANGED BY HAND ({len(dropped)} entr{'y' if len(dropped) == 1 else 'ies'})")
        for entry in dropped:
            print(f"- {entry}")
        return 1
    if not records_looked.there(lock_path(args.spec_dir)):
        stop(f"{lock_path(args.spec_dir)} does not exist: nothing was locked with 'lock'")
    count, changed = lock_problems(args.repo, args.spec_dir, args.head, bool(args.folder))
    where = args.head or ("the folder" if args.folder else "the working tree")
    if changed:
        print(f"tests locked: CHANGED ({len(changed)} of {count} locked file(s) differ in {where})")
        for name, why in sorted(changed.items()):
            print(f"- {name}" + ("" if why == DIFFERS else f" {why}"))
        return 1
    print(f"tests locked: pass ({count} locked file(s) unchanged in {where})")
    return 0


def item_merged(repo, head, entry, name, files):
    """Say whether an earlier item is merged into head: status.json says merged, or a test it locked reached head.

    A locked hash the file already had at the commit the driver recorded as the item's start (its base) was there
    before the item, so reaching head says nothing about the item: only the hashes new since then count.
    """
    if entry.get("state") == "merged" and entry.get("spec") == name:
        return True
    base = entry.get("base")
    if isinstance(base, str) and re.fullmatch(r"[0-9a-f]{40}", base):
        files = {path: value for path, value in files.items() if digest_at(repo, base, path) != value}
    return bool(files) and reached(repo, head, files)


def unlocked_merged_items(repo, project_dir, head, before):
    """Return finding lines for earlier items that are merged into head but whose tests are not in the project lock."""
    folder = os.path.abspath(project_dir)
    folder = folder if split_of(project_dir) else os.path.dirname(folder)
    data, found, entries = project_lock(project_dir)[0], [], on_project.driver_entries(project_dir)
    for name, item_id in on_project.earlier_items(project_dir, before):
        try:
            kept = committed_lock(folder, name, strict=True)
        except UnreadableLock:
            found.append(f"{item_id} ({name}) has a committed tests lock that cannot be read, so whether its "
                         "tests reached this head cannot be told; a person restores it")
            continue
        if not kept or not item_merged(repo, head, entries.get(item_id) or {}, name, locked_files(kept)):
            continue
        for task, body in sorted(kept["tasks"].items()):
            held = data["tasks"].get(f"{item_id}:{task}", {}).get("files", {}) if data else {}
            if any(file not in held for file in body["files"]):
                found.append(f"{item_id} ({name}) is merged but its tests are not in the project lock: "
                             f"run project-add {name}")
                break
    return found


def project_lock_problems(repo, project_dir, head=None, before=None):
    """Return the finding lines for earlier items' locked tests that differ in the working tree or at head.

    A locked test that is absent is not a finding while every item that locked it is merged at a commit this state
    does not hold yet (a feature cut before that item merged, catching up) and no commit this state reaches ever held
    it: see not_yet_here. That history is read once for all the absent files, in full, or the absence is a finding.
    """
    data, bad = project_lock(project_dir)
    if bad:
        return [bad]
    try:
        history = history_of(project_dir)
    except HistoryUnreadable as error:
        return [str(error)]
    found = dropped_from_lock(project_dir, history=history, repo=repo)
    files, corrections = locked_files(data), approved_corrections(project_dir)
    current = {} if head else digests(repo, files)
    owners, entries = {}, on_project.driver_entries(project_dir)
    for key, body in data["tasks"].items():
        for name, value in body["files"].items():
            owners.setdefault(name, []).append((key.split(":", 1)[0], value))
    nows = {name: digest_at(repo, head, name) if head else current[name] for name in sorted(files)}
    excused = excused_absences(repo, head, [name for name, now in nows.items() if now is None], owners, entries)
    for name, value in sorted(files.items()):
        if nows[name] is None:
            if name not in excused:
                found.append(f"{name} is no longer a regular file, and an earlier item locked it in the project lock")
        elif nows[name] not in accepted_hashes(value, corrections.get(name, [])):
            found.append(f"{name} differs from the project tests lock: an earlier item locked it, and no approved "
                         "correction records the change")
    try:
        return found + (unlocked_merged_items(repo, project_dir, head, before) if before else [])
    except HistoryUnreadable as error:
        return found + [f"{error}, so whether an earlier item's tests reached this head cannot be told"]


def excused_absences(repo, head, absent, owners, entries):
    """Return the absent locked files that are "not yet here" (see not_yet_here) and that no reachable commit held."""
    tips = tips_of(repo, head) if absent else None
    cache = {}
    maybe = [name for name in absent if not_yet_here(repo, tips, owners.get(name, []), entries, cache)]
    try:
        held = held_content(repo, tips, {name: {value for _, value in owners[name]} for name in maybe})
    except HistoryUnreadable:
        return set()
    return set(maybe) - held


def verify_lock(args):
    """Verify the spec folder's lock and, for an item of a project, the project lock; exit 1 when any differs."""
    if args.folder:
        on_snapshot.folder_setup(args)
        on_snapshot.folder_no_project(args)
        if args.head:
            raise loop_paths.CannotCheck("--head names a git commit and this folder has no git: the folder is "
                                         "checked as it is now")
        return verify_spec_lock(args)
    code = verify_spec_lock(args)
    if item_of(args.spec_dir) is None:
        return code
    project_dir, where = project_dir_of(args.spec_dir), args.head or "the working tree"
    number = loop_paths.SPEC_FOLDER.match(os.path.basename(os.path.abspath(args.spec_dir)))
    before = feature_of(args.spec_dir) or (int(number.group(1)) if number else None)
    found = project_lock_problems(args.repo, project_dir, args.head, before)
    if found:
        print(f"tests locked: PROJECT LOCK CHANGED ({len(found)} problem(s) with tests of earlier items in {where})")
        for line in found:
            print(f"- {line}")
        return 1
    count = len(locked_files(project_lock(project_dir)[0]))
    print(f"tests locked: pass ({count} project-locked file(s) unchanged in {where})")
    return code
