"""Put back the work-tree files a rolled-back command removed or rewrote while the real index still names them."""
import os
import subprocess
import sys

import interpreter
import loop_paths_snapfiles as snapfiles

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


def git_out(snap, args, index=None, data=None):
    """Run git on a snapshot's private folder for the rollback; return its stdout, or None when it failed."""
    import loop_paths
    env = {**loop_paths.specs_env(), "XDG_CONFIG_HOME": os.devnull, **snap.env(), **loop_paths.LOCAL_ONLY}
    if index:
        env["GIT_INDEX_FILE"] = index
    argv = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-C", snap.top, *args]
    done = loop_paths.RAW_RUN(argv, executable=interpreter.started(argv), capture_output=True, check=False,
                              timeout=loop_paths.GIT_LIMIT, env=env, input=data)
    return done.stdout if done.returncode == 0 else None


def keep_staged(snap, before, after, landed):
    """After `reset --keep` to `before`, put back each file the person had staged that the reset rewrote or removed
    (git saw it as unchanged against the commit the command made); return what could not be put back. `landed` is the
    private index file as the command left it, kept from before the reset (which drops an entry that matches the new
    commit, so the private index no longer says what the command did)."""
    listing, kept = ["ls-files", "-s", "-z"], []
    for name, data in (("index.before", snap.originals.get("index")), ("index.landed", landed)):
        kept.append(os.path.join(snap.folder, name))
        with open(kept[-1], "wb") as handle:
            handle.write(data or b"")
    old, now = kept
    wanted = to_restore(index_entries(git_out(snap, listing, index=old)),
                        index_entries(git_out(snap, listing, index=now)),
                        tree_entries(git_out(snap, ["ls-tree", "-r", "-z", before])),
                        tree_entries(git_out(snap, ["ls-tree", "-r", "-z", after])))

    def checkout(paths):
        """Write these files from the index the command started with."""
        return git_out(snap, ["checkout-index", "-f", "-z", "--stdin"], index=old,
                       data=b"\0".join(paths) + b"\0") is not None
    return put_back(snap.top, wanted, checkout)


def rolled_back(snap):
    """Undo what git did to the work tree when its result cannot be applied: where a command that moves the work tree
    moved HEAD, put the work tree and the (private) index back to the commit HEAD was at, keeping any local change
    (`reset --keep`) and every staged file. A command that does not touch the work tree (commit) needs no reset.
    Return what is left that could not be put back (the caller says it)."""
    import loop_paths
    left = []
    try:
        landed = snap.private_now()
        before, after = snap.resolve(snap.originals), snap.resolve(landed)
        if before and before != after and snap.word in loop_paths.MOVERS:
            if git_out(snap, ["reset", "--keep", "-q", before]) is None:
                left.append("the work tree is as the command left it (a local change stopped the reset)")
            else:
                left.extend(f"{name} (staged, not put back)"
                            for name in keep_staged(snap, before, after or before, landed.get("index")))
    except (loop_paths.NotSet, OSError, subprocess.SubprocessError):
        left.append("the work tree was not verified")
    snap.restore_modes()
    return left


def undo_applied(snap, applied, real, common):
    """Write the original bytes back to every real file the sync-back already wrote; return the names not put back."""
    import loop_paths
    left = []
    for rel in reversed(applied):
        try:
            snapfiles.write_below(real if snapfiles.in_git_folder(rel) else common, rel, snap.originals.get(rel),
                                  snap.base(rel))
        except (loop_paths.NotSet, OSError):
            left.append(rel)
    return left


def failed(snap, error, applied, real, common):
    """Roll back after a sync-back that failed with `error`; return what to raise: the error, or a refusal that also
    names what is left as it is (what could not be put back)."""
    import loop_paths
    left = [f"{rel} (git's file, not put back)" for rel in undo_applied(snap, applied, real, common)]
    left += rolled_back(snap)
    if not left:
        return error
    note = f"; left as it is: {', '.join(left)}"
    if isinstance(error, loop_paths.NotSet):
        return loop_paths.NotSet(f"{error}{note}")
    sys.stderr.write(f"loop: git {snap.word} in {snap.top} was rolled back{note}\n")
    return error
