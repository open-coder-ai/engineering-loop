"""Record test files, lock them in the spec folder, and check the lock until the merge."""
import argparse
import sys

import loop_paths
from loop_md import console_replace
from check_tests_locked_parse import (  # noqa: F401
    APPROVERS, CHANGE_FIELDS, CODE_WRITERS, DROP_FIELDS, InvalidLock, LOCK, PROJECT, REPAIR_NAME, SHA256, approver,
    chain_broken, feature_of, item_of, load_lock, load_manifest, lock_path, locked_files, names_a_person, parse_lock,
    parse_manifest, plain_path, project_dir_of, spec_key, spec_names, split_of, unique_keys, valid_change,
)
from check_tests_locked_approved import (  # noqa: F401
    accepted_hashes, approved_changes, approved_corrections, approved_drops, drop_entries, entries_of, hashes_held,
    starts_elsewhere,
)
from check_tests_locked_files import (  # noqa: F401
    GitFailed, HistoryUnreadable, UnreadableLock, handed_over, present, raw_digest, refuse_build_output,
    regular_in_tree,
)
from check_tests_locked_project import (  # noqa: F401
    ITEM, STATUS, driver_entries, earlier_items, merge_item, merged_specs, project_add, project_sync, record_lock,
    save_project_lock,
)
from check_tests_locked_snapshot import (  # noqa: F401
    FolderHistory, LOCK_LABEL, folder_history, folder_lock_path, folder_no_project, folder_setup, lock_snapshot,
    locks_gone, refuse_gone,
)

from check_tests_locked_git import (  # noqa: F401
    GIT_TIMEOUT, REGULAR_MODES, digest, digest_at, digests, git_run, mode_and_blob_at, stored_bytes,
)
from check_tests_locked_reach import (  # noqa: F401
    FULL_SHA, blobs_in_history, content_as_locked, held_content, modes_agree, not_yet_here, reached, shallow_cut,
    staged_digests, tips_of,
)
from check_tests_locked_history import (  # noqa: F401
    BLOB_BATCH, BLOB_MODES, HISTORY_BYTES, HISTORY_SECONDS, MAX_BYTES, UNREADABLE, History, committed_locks,
    history_for, history_of,
)
from check_tests_locked_lockread import (  # noqa: F401
    DIFFERS, LOCK_UNREADABLE, NOT_REGULAR, changed_in_history, committed_lock, committed_lock_bytes, dropped_from_lock,
    edited_in_lock, lock_problems, project_hashes, project_lock, read_committed_lock,
)
from check_tests_locked_verify import (  # noqa: F401
    excused_absences, item_merged, project_lock_problems, unlocked_merged_items, verify_lock, verify_spec_lock,
)
from check_tests_locked_lock import files_to_lock, lock, record  # noqa: F401


def main(argv=None):
    """Run one of the commands; exit 0 when unchanged, 1 when changed, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="full path: record the handed-over test files before the code is written")
    rec.add_argument("--manifest", required=True, help="where to write the manifest, under .run/handoff/T[nn]/")
    rec.add_argument("files", nargs="*", help="the test files (default: everything changed since HEAD)")
    rec.set_defaults(run=record)
    lck = commands.add_parser("lock", help="add a task's tests to the lock kept in the spec folder until the merge")
    lck.add_argument("spec_dir", help="the spec folder in the specs repo")
    lck.add_argument("--task", required=True, help="task ID, for example T01")
    lck.add_argument("--commit", help="small path: the tests commit whose files are locked")
    lck.add_argument("--manifest", help="full path: the hand-over manifest 'record' wrote")
    lck.add_argument("--also", nargs="+", default=[], metavar="PATH",
                     help="more files to lock: fixtures the tests read, the test runner's configuration")
    lck.add_argument("--drop", nargs="+", default=[], metavar="PATH",
                     help="remove a wrong build-output entry of --task; a wrongly locked real file needs a person")
    lck.add_argument("--pin", nargs="+", default=[], metavar="PATH",
                     help="pin tests (unchanged behaviour, green before the change): exempt from the red record")
    lck.add_argument("--reason", help="why an already locked file has new content, or why an entry is dropped")
    lck.add_argument("--approved-by", help=("reviewer-agent, security-reviewer-agent, verifier-agent or person:<name>; "
                                           "never a code writer"))
    lck.set_defaults(run=lock)
    ver = commands.add_parser("verify-lock", help="compare every locked file with the working tree or a commit")
    ver.add_argument("spec_dir", help="the spec folder in the specs repo")
    ver.add_argument("--head", help="compare this commit instead of the working tree")
    ver.set_defaults(run=verify_lock)
    add = commands.add_parser("project-add", help="project mode: copy a merged item's lock into the project lock")
    add.add_argument("spec_dir", help="the item's spec folder in the specs repo")
    add.set_defaults(run=project_add)
    syn = commands.add_parser("project-sync", help="project mode: add every merged item the project lock is missing")
    syn.add_argument("project_dir", help="the 'project' folder in the project's folder of the specs repo")
    syn.set_defaults(run=project_sync)
    for sub in (rec, lck, ver):
        sub.add_argument("--repo", default=".", help="the repository (default: current directory)")
        sub.add_argument("--folder", help="folder mode, no git: the plain folder chosen with loop_paths.py set "
                                          "--folder; best-effort, hashes of the bytes on disk (replaces --repo)")
    ver.add_argument("--anchor", help="with --folder: the head hash you kept (folder_backend.py head); required")
    args = parser.parse_args(argv)
    if getattr(args, "folder", None):
        return loop_paths.run_folder(args.run, args)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
