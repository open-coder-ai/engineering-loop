"""Put back the work-tree files a rolled-back command removed or rewrote while the real index still names them."""
import os

GITLINK = b"160000"


def tree_entries(out):
    """Return {path: (mode, blob)} from `ls-tree -r -z` output."""
    found = {}
    for item in (out or b"").split(b"\0"):
        meta, _, path = item.partition(b"\t")
        parts = meta.split(b" ")
        if path and len(parts) == 3 and parts[0] != GITLINK:
            found[path] = (parts[0], parts[2])
    return found


def index_entries(out):
    """Return {path: (mode, blob)} of the stage-0 entries from `ls-files -s -z` output."""
    found = {}
    for item in (out or b"").split(b"\0"):
        meta, _, path = item.partition(b"\t")
        parts = meta.split(b" ")
        if path and len(parts) == 3 and parts[2] == b"0" and parts[0] != GITLINK:
            found[path] = (parts[0], parts[1])
    return found


def to_restore(old_index, now_index, before, after):
    """Return the paths `reset --keep` to `before` rewrote though the person's index holds them differently.

    git treats a path whose index entry matches the commit the command made as unchanged, so the reset writes the old
    commit's file over it, or deletes it when the old commit has none. A path is put back when the index before the
    command held something other than the old commit, the two commits differ there, and the command left the index
    entry as it was. Return {path: old index entry, or None when the index had no entry}."""
    found = {}
    for path in set(old_index) | set(before):
        if (old_index.get(path) != before.get(path) and before.get(path) != after.get(path)
                and now_index.get(path) == old_index.get(path)):
            found[path] = old_index.get(path)
    return found


def put_back(top, wanted, checkout):
    """Rewrite the files named in `wanted` from the old index (checkout(paths) does that), or remove the ones the old
    index had no entry for; return the paths that could not be put back."""
    left, write = [], []
    for path, entry in wanted.items():
        name = os.path.join(top, os.fsdecode(path))
        if entry is not None:
            write.append(path)
        elif os.path.lexists(name) and not os.path.isdir(name):
            try:
                os.remove(name)
            except OSError:
                left.append(os.fsdecode(path))
    if write and not checkout(write):
        left.extend(os.fsdecode(path) for path in write)
    return left
