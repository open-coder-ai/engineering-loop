"""Folder mode for the spec, plan and build scripts: the change set between snapshots and the facts progress shows.

Best-effort, as loop_paths.py set --folder says: a change is found only when a snapshot (or the live folder) is
compared, never refused at write time. A snapshot is named by its number or `latest`; `0` is the empty folder; no head
means the live folder, read now and never stored. Git mode never reaches this file: mode() is None unless the folder
was chosen with loop_paths.py set --folder.
"""
import difflib
import os
import time

import folder_backend
import loop_paths
from loop_md import stop

EMPTY = "0"
UNREAD_NOTE = "unreadable file: its content was not read"
BINARY = "a binary or large file changed: its content was not read"


def in_git(folder):
    """Say whether a folder is, or is inside, a git work tree: it or an ancestor holds a .git folder or file."""
    while True:
        if os.path.exists(os.path.join(folder, ".git")):
            return True
        parent = os.path.dirname(folder)
        if parent == folder:
            return False
        folder = parent


def mode(repo):
    """Return (real folder, state folder) when the folder was chosen for folder mode, else None."""
    if not os.path.exists(os.path.join(loop_paths.home(), loop_paths.FOLDER_MODE)):
        return None
    real = os.path.realpath(repo)
    try:
        found = loop_paths.folder_records().get(real)
    except loop_paths.CannotCheck as error:
        if in_git(real):
            return None
        stop(f"cannot check: {error}")
    return (real, found["state"]) if found else None


def stored(state, ref):
    """Return (snapshot number, manifest, unreadable paths) of a stored snapshot; `0` is the empty folder."""
    try:
        if ref == EMPTY:
            return 0, {}, []
        entry = folder_backend.pick(folder_backend.chain(state), str(ref))
        return entry["n"], folder_backend.manifest_of(state, entry), folder_backend.unreadable_of(entry)
    except folder_backend.Stop as error:
        stop(str(error) if str(error).startswith("cannot") else f"cannot check: {error}")


def live(root, state):
    """Return (manifest, unreadable paths) of the folder as it is now, read-only: nothing is copied or logged."""
    limits = {"file": folder_backend.MAX_FILE_BYTES, "entries": folder_backend.MAX_ENTRIES,
              "deadline": time.monotonic() + folder_backend.DEADLINE_SECONDS}
    try:
        files, _, unreadable = folder_backend.scan(root, state, limits)
    except (folder_backend.Stop, OSError) as error:
        stop(str(error) if str(error).startswith("cannot") else f"cannot check: {error}")
    return files, unreadable


def sides(repo, base, head):
    """Return (state, (old files, new files), unreadable paths of the newer side, where each side reads its bytes)."""
    root, state = mode(repo)
    old = stored(state, base)
    if head:
        new = stored(state, head)
        files, unreadable = new[1], new[2]
        number = new[0]
    else:
        files, unreadable = live(root, state)
        number = None
    return root, state, (old[0], number), (old[1], files), unreadable


def changed(repo, base, head):
    """Return (added, removed, modified, unreadable) path lists between a snapshot and another or the live folder."""
    _, _, _, (old, new), unreadable = sides(repo, base, head)
    added, removed, modified = folder_backend.compare(old, new)
    return added, removed, modified, unreadable


def changed_files(repo, base, head):
    """Return the paths that differ, with the newer side's unreadable files (their content is unknown, so changed)."""
    added, removed, modified, unreadable = changed(repo, base, head)
    return sorted({*added, *removed, *modified, *unreadable})


def text_of_side(root, state, numbers, info, rel, newer):
    """Return the bytes of one file on one side: a stored copy, or the live file when the newer side is the live one."""
    if info is None:
        return b""
    if newer and numbers[1] is None:
        try:
            with open(os.path.join(root, rel), "rb") as source:
                return source.read(folder_backend.MAX_DIFF_BYTES + 1)
        except OSError:
            return None
    return folder_backend.blob_bytes(state, rel, info, numbers[1] if newer else numbers[0])


def diff_pairs(repo, base, head):
    """Yield (path, old text, new text) per changed text file; (path, None, why) for one whose text is not read."""
    root, state, numbers, (old, new), unreadable = sides(repo, base, head)
    added, removed, modified = folder_backend.compare(old, new)
    for rel in sorted(set(added + removed + modified) - set(unreadable)):
        before, after = old.get(rel), new.get(rel)
        if before and after and before["sha256"] == after["sha256"]:
            continue  # a mode change only: no text changed
        if max((side["size"] for side in (before, after) if side), default=0) > folder_backend.MAX_DIFF_BYTES:
            yield rel, None, BINARY
            continue
        try:
            first = text_of_side(root, state, numbers, before, rel, False)
            second = text_of_side(root, state, numbers, after, rel, True)
        except folder_backend.Stop as error:
            stop(f"cannot check: {error}")
        left, right = (None if data is None else folder_backend.text_of(data) for data in (first, second))
        yield (rel, None, BINARY) if left is None or right is None else (rel, left, right)
    for rel in unreadable:
        yield rel, None, UNREAD_NOTE


def lines_of(text):
    """Return a text's lines as git counts them: split on newline only, no empty last line."""
    pieces = text.split("\n")
    return pieces[:-1] if pieces and pieces[-1] == "" else pieces


def diff_text(repo, base, head, unread):
    """Return a git-style -U0 diff of the text files that changed; a file not read adds to `unread`.

    A live file that is binary or large is left out, as git leaves one with no text, so the caller reads it from the
    folder. Anything else not read (a stored binary, an unreadable file) adds (path, reason) to `unread`.
    """
    out, root = [], mode(repo)[0]
    for rel, left, right in diff_pairs(repo, base, head):
        if left is None:
            if right == UNREAD_NOTE or head or not os.path.isfile(os.path.join(root, rel)):
                unread.append((rel, right))
            continue
        out.append(f"diff --git a/{rel} b/{rel}")
        out.extend(difflib.unified_diff(lines_of(left), lines_of(right), f"a/{rel}", f"b/{rel}", n=0, lineterm=""))
    return "\n".join(out) + "\n" if out else ""


def numstat(repo, base, head):
    """Return [(lines added, lines removed, path)] for each changed text file; a binary file has none, as in git."""
    found = []
    for rel, left, right in diff_pairs(repo, base, head):
        if left is None:
            continue
        added = removed = 0
        for line in difflib.unified_diff(lines_of(left), lines_of(right), n=0, lineterm=""):
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
        found.append((added, removed, rel))
    return found


def facts(repo):
    """Return the production key, branch, short head and pushed state progress.md shows, from the snapshot log."""
    root, state = mode(repo)
    try:
        entries = folder_backend.chain(state) if os.path.exists(os.path.join(state, "log.jsonl")) else []
    except folder_backend.Stop as error:
        stop(f"cannot check: {error}")
    return {"Production repo": root, "Branch": "none (no git)",
            "Head commit": entries[-1][0][:7] if entries else "none", "Pushed": "n/a (no git)"}
