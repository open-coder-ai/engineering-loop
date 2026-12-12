"""Folder-mode lock reads of check_tests_locked.py (H5 split, moved unchanged)."""
import argparse
import os
import loop_paths
from check_tests_locked_parse import InvalidLock, LOCK, item_of, lock_path, parse_lock

LOCK_LABEL = "tests lock"  # the label of the snapshot 'lock' takes in folder mode: where a lock's history starts


def folder_setup(args):
    """Folder mode: point the run at the plain folder chosen with 'loop_paths.py set --folder'; CannotCheck if not."""
    folder, args.state = loop_paths.folder_state(args.folder)
    args.repo = args.folder = folder
    return folder


def folder_no_project(args):
    """Refuse a spec folder that is an item of a project: folder mode carries single runs only."""
    if item_of(args.spec_dir) is not None:
        raise loop_paths.CannotCheck(f"{args.spec_dir} is an item of a project, and folder mode has no project mode")


def folder_lock_path(args):
    """Return the lock's path inside the folder; CannotCheck when outside, as no snapshot would hold its history."""
    path = os.path.realpath(lock_path(args.spec_dir))
    if not loop_paths.inside(path, args.folder) or path == args.folder:
        raise loop_paths.CannotCheck(f"the tests lock {path} is not inside the folder {args.folder}, so no snapshot "
                                     "would hold its history: put the spec folder inside the folder")
    return os.path.relpath(path, args.folder).replace(os.sep, "/")


class FolderHistory:
    """The lock as every snapshot of the chained log held it, newest first (what History is for a git specs repo)."""

    def __init__(self, state, rel):
        """Read the lock at `rel` from every snapshot; a version that cannot be read or was unreadable is noted.

        first_label is the label of the oldest snapshot that holds a readable version of the lock.
        """
        import folder_backend

        self.locks, self.unreadable, self.first_label = [], False, None
        try:
            for _, entry in reversed(folder_backend.chain(state)):
                if rel in folder_backend.unreadable_of(entry):
                    self.unreadable = True
                    continue
                info = folder_backend.manifest_of(state, entry).get(rel)
                if info is None:
                    continue
                try:
                    content = folder_backend.blob_bytes(state, rel, info, entry["n"])
                    self.locks.append({"tasks": parse_lock(content)["tasks"]})
                    self.first_label = entry.get("label")
                except InvalidLock:
                    self.unreadable = True
        except folder_backend.Stop as error:
            raise loop_paths.CannotCheck(str(error)) from error

    def locks_of(self, folder):
        """Return every snapshot's version of the lock (the folder is the one the history was read for)."""
        return self.locks

    def unreadable_in(self, folder):
        """Say whether any snapshot's version of the lock could not be read."""
        return self.unreadable


def locks_gone(args, skip=None):
    """Return the tests locks the newest snapshot holds that are no longer at their path in the folder, bar `skip`.

    A lock that moved with its spec folder, or was deleted, is a lock whose history cannot be followed: refused.
    """
    import folder_backend

    if not os.path.exists(os.path.join(args.state, "log.jsonl")):
        return []
    try:
        entries = folder_backend.chain(args.state)
        newest = folder_backend.manifest_of(args.state, entries[-1][1]) if entries else {}
    except folder_backend.Stop as error:
        raise loop_paths.CannotCheck(str(error)) from error
    return sorted(name for name in newest if name.rsplit("/", 1)[-1] == LOCK and name != skip
                  and not os.path.lexists(os.path.join(args.folder, *name.split("/"))))


def refuse_gone(args, skip=None):
    """Refuse (CannotCheck) when a lock the newest snapshot holds is gone from its path."""
    gone = locks_gone(args, skip)
    if gone:
        raise loop_paths.CannotCheck(f"{gone[0]} held a tests lock in the newest snapshot and is gone from there"
                                     + (f" (and {len(gone) - 1} more)" if len(gone) > 1 else "")
                                     + ": a moved or deleted lock has no history to compare; put it back")


def folder_history(args):
    """Verify the snapshot store against the anchor the person kept, then return the lock's FolderHistory.

    Refused (CannotCheck) with no history for the lock at its current path, with a lock that began anywhere but at a
    snapshot 'lock' took, and with a lock the newest snapshot holds that is gone from its path.
    """
    rel = folder_lock_path(args)
    if not args.anchor:
        raise loop_paths.CannotCheck("no anchor given: pass --anchor <hash> from `folder_backend.py head`; without "
                                     "it a rewritten snapshot log cannot be told from the real one")
    loop_paths.check_folder(argparse.Namespace(folder=args.folder, anchor=args.anchor))
    refuse_gone(args, skip=rel)
    history = FolderHistory(args.state, rel)
    if not history.locks and not history.unreadable:
        raise loop_paths.CannotCheck(f"no history for this lock: no snapshot holds {rel}; run lock again (it takes "
                                     "one), then check")
    if history.locks and history.first_label != LOCK_LABEL:
        raise loop_paths.CannotCheck(f"no history for this lock: the first snapshot to hold {rel} was not taken by "
                                     "lock, so it may already hold an edited lock")
    return history


def lock_snapshot(args):
    """Take the snapshot that starts, or extends, the lock's history; its head is the anchor to keep."""
    import folder_backend

    options = argparse.Namespace(root=args.folder, state=args.state, label=LOCK_LABEL,
                                 max_file_bytes=folder_backend.MAX_FILE_BYTES, max_entries=folder_backend.MAX_ENTRIES)
    try:
        folder_backend.do_snapshot(options)
    except folder_backend.Stop as error:
        raise loop_paths.CannotCheck(str(error)) from error
    print("tests locked: keep the head above as your anchor (best-effort: it proves nothing if the folder's writer "
          "can also change where you keep it)")
