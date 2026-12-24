"""Folder-mode delivery primitives for the project driver: chain entries, work copies, change sets, one chain lock.

Standalone: nothing calls this yet. Best-effort, as folder_backend.py is: a change to the staging folder is found when
`outside` or a delivery compares it, never refused at write time. Every primitive takes `state`, the folder that holds
the snapshot store, and names a snapshot by its chain entry hash (what `folder_backend.py head` prints). A refusal is
`Refused` with one line and changes nothing; `apply` returns a "moved" result instead, so the driver can park the item.
"""
import argparse
import contextlib
import hashlib
import io
import os
import time

import folder_backend
from gate_base_files import replace_waiting
import loop_paths

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

LOCK = "chain.lock"
WAIT_SECONDS = 30
SPARE = ".old"  # the staging folder, set aside while a new one is moved in


class Refused(Exception):
    """A primitive refused: one line naming the condition, and nothing was changed."""


def limits():
    """Return the scan limits folder_backend uses by default."""
    return {"file": folder_backend.MAX_FILE_BYTES, "entries": folder_backend.MAX_ENTRIES,
            "deadline": time.monotonic() + folder_backend.DEADLINE_SECONDS}


def quietly(call, **named):
    """Run a folder_backend command with its output dropped; a fault of its own is a refusal."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            call(argparse.Namespace(**named))
    except folder_backend.Stop as error:
        raise Refused(str(error)) from error


def entries_of(state):
    """Return the chain's (hash, entry) pairs, or refuse when the log cannot be read."""
    try:
        return folder_backend.chain(state)
    except folder_backend.Stop as error:
        raise Refused(f"the snapshot chain cannot be read: {error}") from error


def files_of(state, entry):
    """Return the manifest of a chain entry, or refuse when the store does not match it."""
    try:
        return folder_backend.manifest_of(state, entry)
    except folder_backend.Stop as error:
        raise Refused(f"the snapshot store cannot be read: {error}") from error


def tip_of(state):
    """Return (hash, entry) of the newest chain entry."""
    found = entries_of(state)
    if not found:
        raise Refused(f"the chain in {state} holds no snapshot")
    return found[-1]


def base_of(state, base):
    """Return (hash, entry) of the chain entry named base."""
    for name, entry in entries_of(state):
        if name == base:
            return name, entry
    raise Refused(f"the chain holds no entry {str(base)[:12]}: it was shortened or rewritten")


def linked_above(path):
    """Return the first link at or above a path, else None."""
    while True:
        if os.path.islink(path):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def ancestors(rel):
    """Return the folder paths above a manifest path, nearest last."""
    parts = rel.split("/")
    return ["/".join(parts[:count]) for count in range(1, len(parts))]


def check_names(files):
    """Refuse names no folder can hold: a NUL, a file and a folder, or two spellings of one path by lower() case."""
    seen = {}
    for rel in files:
        if "\0" in rel:
            raise Refused(f"the snapshot holds a path with a NUL byte: {rel!r}")
        for path in [*ancestors(rel), rel]:
            other = seen.setdefault(path.lower(), path)
            if other != path:
                raise Refused(f"the snapshot holds {other!r} and {path!r}, which differ only in case")
        for above in ancestors(rel):
            if above in files:
                raise Refused(f"the snapshot holds {above!r} as a file and as a folder above {rel!r}")


def work_copy(state, snapshot, dest):
    """Copy a chain entry's snapshot into an absent or empty folder (the backend refuses a full one); return it."""
    _, entry = base_of(state, snapshot)
    dest = os.path.abspath(dest)
    link = linked_above(dest)
    if link:
        raise Refused(f"{link} is a link at or above {dest}: a work copy is not made through a link")
    check_names(files_of(state, entry))
    quietly(folder_backend.do_checkout, state=state, snapshot=str(entry["n"]), dest=dest)
    return dest


def folder_files(state, folder):
    """Return ({path: info} of the folder now, unreadable paths); an absent folder holds nothing."""
    if not os.path.isdir(folder):
        return {}, []
    try:
        found = folder_backend.scan(folder, state, limits())
    except (folder_backend.Stop, OSError) as error:
        raise Refused(f"{folder} cannot be read: {getattr(error, 'strerror', None) or error}") from error
    return found[0], found[2]


def change_set(state, base, work):
    """Return what a work folder changed since the base snapshot: added and modified files, and removed paths."""
    _, entry = base_of(state, base)
    if not os.path.isdir(work):
        raise Refused(f"{work} is not a folder")
    new, unreadable = folder_files(state, work)
    if unreadable:
        raise Refused(f"{work} holds files that cannot be read, so their change is unknown: "
                      f"{', '.join(unreadable[:10])}")
    added, removed, modified = folder_backend.compare(files_of(state, entry), new)
    return {"base": base, "work": os.path.abspath(work), "added": {rel: new[rel] for rel in added},
            "modified": {rel: new[rel] for rel in modified}, "removed": removed}


def put_file(source, target, rel, info):
    """Write one file of a change set into the tree, refusing a source that no longer matches the hash it was given."""
    fd = folder_backend.open_regular(source)
    if fd is None:
        raise Refused(f"{rel} is gone or not a regular file in the work folder")
    digest = hashlib.sha256()
    os.makedirs(os.path.dirname(target), exist_ok=True)
    temp = f"{target}.{os.getpid()}.tmp"
    try:
        with open(temp, "wb") as out:
            for chunk in folder_backend.read_chunks(fd, rel, limits()):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != info["sha256"]:
            raise Refused(f"{rel} changed in the work folder after the change set was taken")
        os.chmod(temp, info["mode"])
        replace_waiting(temp, target)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def overlay(tree, changes):
    """Remove a change set's removed paths (and folders they empty), then write its files into a tree."""
    try:
        for rel in changes["removed"]:
            target = os.path.join(tree, *folder_backend.safe_parts(rel))
            if os.path.lexists(target):
                os.remove(target)
            for above in reversed(ancestors(rel)):
                folder = os.path.join(tree, *above.split("/"))
                if os.path.isdir(folder) and not os.listdir(folder):
                    os.rmdir(folder)
        for rel, info in sorted({**changes["added"], **changes["modified"]}.items()):
            put_file(os.path.join(changes["work"], *folder_backend.safe_parts(rel)),
                     os.path.join(tree, *folder_backend.safe_parts(rel)), rel, info)
    except (folder_backend.Stop, OSError, ValueError) as error:
        raise Refused(f"the change set could not be applied: {getattr(error, 'strerror', None) or error}") from error


def moved_paths(before, current, changes):
    """Return the change set's paths that meet a tip change: same path, different result, or a parent/child pair."""
    ours = {**changes["added"], **changes["modified"]}
    theirs = {rel for rel in set(before) | set(current) if before.get(rel) != current.get(rel)}
    parents = {above for rel in theirs for above in ancestors(rel)}
    return sorted(rel for rel in set(ours) | set(changes["removed"])
                  if (rel in theirs and current.get(rel) != ours.get(rel)) or rel in parents
                  or any(above in theirs for above in ancestors(rel)))


def apply(state, tip, changes, dest):
    """Build the tip's tree plus a change set in dest; refuse (a "moved" result) a path both sides changed."""
    name, entry = base_of(state, tip)
    before = files_of(state, base_of(state, changes["base"])[1])
    current = files_of(state, entry)
    both = moved_paths(before, current, changes)
    if both:
        return {"result": "moved", "paths": both}
    check_names({**{rel: info for rel, info in current.items() if rel not in changes["removed"]},
                 **changes["added"], **changes["modified"]})
    work_copy(state, name, dest)
    try:
        overlay(dest, changes)
    except Refused:
        loop_paths.rmtree(dest, ignore_errors=True)
        raise
    return {"result": "applied", "tree": dest, "tip": name}


def lock_taken(handle):
    """Take the lock without waiting; say whether it was taken."""
    try:
        if fcntl:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return False
    return True


@contextlib.contextmanager
def locked(state, wait=WAIT_SECONDS):
    """Hold the one chain lock of a store (every split shares it) for the block; closing the file frees it."""
    os.makedirs(state, exist_ok=True)
    with open(os.path.join(state, LOCK), "a+b") as handle:
        end = time.monotonic() + wait
        while not lock_taken(handle):
            if time.monotonic() >= end:
                raise Refused(f"another writer holds the chain lock of {state}: it was not free within {wait} s")
            time.sleep(0.05)
        yield


def outside(state, staging, delivered_tip):
    """Compare the live staging folder with the last delivery; `ahead` counts chain entries newer than that delivery."""
    _, entry = base_of(state, delivered_tip)
    live, unreadable = folder_files(state, staging)
    added, removed, modified = folder_backend.compare(files_of(state, entry), live)
    ahead = len(entries_of(state)) - entry["n"]
    return {"added": added, "removed": removed, "modified": modified, "unreadable": unreadable, "ahead": ahead}


def swap(tree, staging):
    """Move a finished tree in as the staging folder, the old one set aside until the new one is in place."""
    spare = staging + SPARE
    if os.path.lexists(spare):
        loop_paths.rmtree(spare)
    if os.path.lexists(staging):
        replace_waiting(staging, spare)
    try:
        replace_waiting(tree, staging)
    except OSError as error:
        raise Refused(f"the tree could not be moved into {staging}: {error.strerror}; call again to recover") from error
    loop_paths.rmtree(spare, ignore_errors=True)


def recover(state, staging):
    """Finish a delivery cut off after its snapshot: staging gone or one entry behind is rebuilt from the tip."""
    found = entries_of(state)
    name, tip = found[-1]
    live = folder_files(state, staging)[0]
    behind = len(found) > 1 and live == files_of(state, found[-2][1])
    if live == files_of(state, tip) and os.path.isdir(staging):
        loop_paths.rmtree(staging + SPARE, ignore_errors=True)
        return False
    if not os.path.isdir(staging) or behind:
        loop_paths.rmtree(staging + ".restage", ignore_errors=True)
        swap(work_copy(state, name, staging + ".restage"), staging)
        return True
    return False


def delivery_snapshot(state, staging, tree, expect_tip, label, wait=WAIT_SECONDS):
    """Under the chain lock: recover a cut-off delivery, snapshot the tree, then move it into staging."""
    with locked(state, wait):
        recovered = recover(state, staging)
        name, _ = tip_of(state)
        if name != expect_tip:
            raise Refused(f"the chain moved: its newest entry is {name[:12]}, not {str(expect_tip)[:12]}, the one "
                          "the tree was built on")
        check_names(folder_files(state, tree)[0])
        found = outside(state, staging, name)
        paths = sorted({*found["added"], *found["removed"], *found["modified"], *found["unreadable"]})
        if paths:
            raise Refused("staging was changed outside the driver, and a delivery would overwrite it: "
                          f"{', '.join(paths[:10])}")
        quietly(folder_backend.do_snapshot, state=state, root=tree, label=label,
                max_file_bytes=folder_backend.MAX_FILE_BYTES, max_entries=folder_backend.MAX_ENTRIES)
        newest, entry = tip_of(state)
        swap(tree, staging)
        return {"hash": newest, "n": entry["n"], "recovered": recovered}
