"""Reads of the kept and committed tests locks in check_tests_locked.py (H5 split, moved unchanged)."""
import os
from loop_md import read_text, tracked_at
from check_tests_locked_approved import approved_changes, approved_drops, entries_of, hashes_held, starts_elsewhere
from check_tests_locked_files import GitFailed, HistoryUnreadable, UnreadableLock, regular_in_tree
from check_tests_locked_git import digests, digests_at, digests_staged, git_run
from check_tests_locked_history import committed_locks, history_for
from check_tests_locked_parse import (LOCK, InvalidLock, item_of, load_lock, lock_path, locked_files, parse_lock,
                                      project_dir_of)
import loop_paths
import records_looked

LOCK_UNREADABLE = "this spec's lock history holds a version that cannot be read"
DIFFERS, NOT_REGULAR = "differs from the tests lock", "is no longer a regular file"


def lock_problems(repo, spec_dir, head=None, raw=False, staged=False):
    """Return (locked file count, {file: why} for locked files that differ or are no longer regular files).

    With raw (folder mode) a locked regular file that cannot be read is a refusal to check (CannotCheck), never clean.
    With staged (and no head) a locked file is read as the index holds it, which is what a plain commit commits.
    """
    files = locked_files(load_lock(spec_dir))
    found = {}
    if head:
        current = digests_at(repo, head, list(files))
    else:
        current = digests_staged(repo, list(files)) if staged and not raw else digests(repo, files, raw)
    for name, value in files.items():
        now = current[name]
        if raw and now is None and regular_in_tree(repo, name):
            raise loop_paths.CannotCheck(f"{name} is a regular file that cannot be read, so it was not checked")
        if now is None:
            found[name] = NOT_REGULAR
        elif now != value:
            found[name] = DIFFERS
    return len(files), found


def changed_in_history(spec_dir, locks=None):
    """Return the locked files that hold, now, a hash other than one an old lock version held, or dropped; sorted."""
    history = committed_locks(spec_dir) if locks is None else locks
    if not history or not records_looked.there(lock_path(spec_dir)):
        return []
    return sorted(name for name, values in hashes_held(history, load_lock(spec_dir))[1].items() if len(values) > 1)


def project_hashes(spec_dir, names):
    """Return {file: hashes the project lock held, now or committed} for an item's spec folder; {} for a single run."""
    if not names or item_of(spec_dir) is None:
        return {}
    project = project_dir_of(spec_dir)
    data, _ = project_lock(project)
    versions = ([data] if data else []) + committed_locks(project)
    return {name: {files[name] for files in map(locked_files, versions) if name in files} for name in names}


def edited_in_lock(spec_dir, locks=None):
    """Return the locked files that have had a hash, now or in a committed lock, no approved change accounts for."""
    history = committed_locks(spec_dir) if locks is None else locks
    if not history or not records_looked.there(lock_path(spec_dir)):
        return []
    data = load_lock(spec_dir)
    approved = approved_changes(data)
    first, held = hashes_held(history, data)
    known = project_hashes(spec_dir, {change["file"] for change in data["changes"]})
    return [
        f"{name} has had another hash in the lock than the one first committed, with no approved change recorded"
        for name in sorted(held)
        if any(value != first[name] and (name, value) not in approved for value in held[name])
    ] + [
        f"{name} has a change recorded that starts from a hash the lock never held first"
        for name in sorted({change["file"] for change in data["changes"]})
        if name in first and starts_elsewhere(next(change for change in data["changes"] if change["file"] == name),
                                              first[name], known.get(name, ()))
    ]


def dropped_from_lock(spec_dir, history=None, unreadable=True, repo=None, kept="committed in the specs repo"):
    """Return what the lock no longer holds that a committed version of it did, bar recorded and qualifying drops.

    `kept` says where the earlier versions were kept, for the message when the lock file is gone.
    """
    history = history_for(spec_dir, history)
    resolved = os.path.realpath(spec_dir)
    locks = [] if history is None else history.locks_of(resolved)
    was = entries_of(locks)
    cannot = [LOCK_UNREADABLE] if unreadable and history is not None and history.unreadable_in(resolved) else []
    if not was:
        return cannot
    if not records_looked.there(lock_path(spec_dir)):
        return cannot + [f"{lock_path(spec_dir)} was {kept} and is gone"]
    data = load_lock(spec_dir)
    allowed = approved_drops(data, tracked_at(repo) if repo else ())
    gone = [
        f"{task} no longer locks {name}"
        for task, name in sorted(was)
        if name not in data["tasks"].get(task, {}).get("files", {}) and (task, name) not in allowed
    ]
    return cannot + gone + edited_in_lock(spec_dir, locks)


def project_lock(project_dir):
    """Return (the project lock, None), or (None, a finding line) when the file is not a tests lock."""
    path = lock_path(project_dir)
    if not records_looked.there(path):
        return {"tasks": {}, "changes": []}, None
    try:
        return parse_lock(read_text(path)), None
    except (InvalidLock, UnicodeDecodeError):
        return None, f"{path} is not a project tests lock written by 'project-add'"


def committed_lock_bytes(folder, spec):
    """Return the committed bytes of a spec folder's tests lock (see read_committed_lock); GitFailed when git cannot."""
    try:
        return read_committed_lock(folder, spec)
    except HistoryUnreadable as error:  # a specs repo whose config or hooks are refused
        raise GitFailed(str(error)) from error


def read_committed_lock(folder, spec):
    """Return the bytes of a spec folder's tests lock as committed in the specs repo's HEAD, None when there is none.

    No repository, no commit yet and no such file read as none; a git that fails any other way raises GitFailed, so a
    failure is never read as "no committed lock".
    """
    top = git_run(folder, ["rev-parse", "--show-toplevel"], text=True, encoding="utf-8", errors="replace")
    if top.returncode != 0:
        import folder_specs  # a plain specs folder keeps no commit: its lock is the file it holds, never "none"

        return folder_specs.lock_bytes(folder, spec)
    root = os.path.realpath(top.stdout.strip())
    relative = os.path.relpath(os.path.join(os.path.realpath(folder), spec, LOCK), root).replace(os.sep, "/")
    head = git_run(root, ["rev-parse", "--verify", "--quiet", "HEAD"])
    if head.returncode != 0:
        if head.stdout or head.stderr:
            raise GitFailed(f"git could not read HEAD of {root}")
        return None  # --quiet: nothing printed and exit 1 is a repository with no commit
    tree = git_run(root, ["ls-tree", "-z", "HEAD", "--", relative])
    if tree.returncode != 0:
        raise GitFailed(f"git could not list {relative} at HEAD of {root}")
    if not tree.stdout:
        return None
    shown = git_run(root, ["show", f"HEAD:{relative}"])
    if shown.returncode != 0:
        raise GitFailed(f"git could not read {relative} at HEAD of {root}")
    return shown.stdout


def committed_lock(folder, spec, strict=False):
    """Return the tests lock of a spec folder as committed in the specs repo's HEAD, None when there is none.

    With strict, a committed lock that does not parse raises UnreadableLock instead of reading as none.
    """
    content = committed_lock_bytes(folder, spec)
    try:
        return parse_lock(content) if content is not None else None
    except InvalidLock as error:
        if strict:
            raise UnreadableLock(str(error)) from error
        return None
