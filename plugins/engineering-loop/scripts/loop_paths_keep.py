"""What a snapshot carries besides the refs (reflogs, FETCH_HEAD, ORIG_HEAD), and a config another process wrote."""
import os
import re

import loop_paths_below as below
from loop_paths_files import anchor_of, NotSet
from loop_paths_snapfiles import CONFIG_FILE_WORDS, open_below

KEPT = ("ORIG_HEAD", "FETCH_HEAD")  # files of the git folder that git writes and later reads (`reset ORIG_HEAD`)
HEX_ID = re.compile(r"^[0-9a-f]{40,64}\n?$")


def in_git_folder(rel):
    """Return whether a kept file belongs to the worktree's own git folder (the logs of refs are the common one's)."""
    return rel in KEPT or rel == "logs/HEAD"


def extra(rel):
    """Return whether a file of the snapshot is one of these (a command's undo does not compare them: git writes a
    reflog line for the very reset that undoes)."""
    return in_git_folder(rel) or rel.startswith("logs/")


def refusal(rel, new, head_ok):
    """Return why git's new text for a file cannot be carried back (a form the loop does not carry), or None."""
    text = (new or b"").decode("utf-8", "replace")
    if (rel.startswith("refs/") and new is not None and not (HEX_ID.match(text) or head_ok(new))
            or rel == "ORIG_HEAD" and new is not None and not HEX_ID.match(text)):
        return f"git wrote {rel} in a form the loop does not carry; nothing was applied."
    if rel == "HEAD" and (new is None or not head_ok(new)):
        return "git wrote a HEAD the loop does not carry; nothing was applied."
    return None


def files(snap, base, shown, logs_base, logs_shown):
    """Yield (relative name, bytes) of the kept files below a folder: ORIG_HEAD and FETCH_HEAD, logs/HEAD and every
    reflog under logs/refs (a link, a pipe or a name the loop does not carry is refused, as for the refs)."""
    import loop_paths
    for name in KEPT:
        data = loop_paths.read_below(base, name, os.path.join(shown, name))
        if data is not None:
            yield name, data
    for parent, where, wanted in ((base, shown, "HEAD"), (logs_base, logs_shown, "refs")):
        if "logs" not in below.listdir(parent):
            continue
        logs = open_below(parent, "logs")
        try:
            if wanted == "HEAD":
                data = loop_paths.read_below(logs, "HEAD", os.path.join(where, "logs", "HEAD"))
                if data is not None:
                    yield "logs/HEAD", data
            elif "refs" in below.listdir(logs):
                refs = open_below(logs, "refs")
                try:
                    yield from loop_paths.walk_below(refs, os.path.join(where, "logs", "refs"), "logs/refs/",
                                                     not snap.strict)
                finally:
                    below.close(refs)
        finally:
            below.close(logs)


def carry(snap, root, real, common):
    """Copy the kept files of the real git folders into the private one, remembering each as it was."""
    for rel, data in files(snap, real, snap.real, common, snap.common):
        snap.originals[rel] = data
        snap.create(root, rel, data)


def now(snap, root, found):
    """Add the kept files of the private folder to `found`."""
    for rel, data in files(snap, root, snap.folder, root, snap.folder):
        found[rel] = data


def replaced(snap):
    """Say whether a config of the repository was replaced while git ran in a way the loop cannot accept. A change by
    another process whose settings all pass the allow-list (a `git config branch.x.description` beside a status) is
    taken as the new base the command's own settings merge into; anything else (a file swapped in with the same text,
    a setting outside the list, a file that cannot be read) is a replacement."""
    import loop_paths
    if loop_paths.config_signature(snap.top) == snap.signature:
        return False
    try:
        if loop_paths.config_refusal(snap.top):
            return True
        written = loop_paths.regular_bytes(os.path.join(snap.common, "config"), snap.top) or b""
    except (loop_paths.NotSet, OSError):
        return True
    if written == snap.config:
        return True  # kept as it was: a file replaced with the same text is still refused (conservative; git runs
        # on the private copy, so this guards nothing the allow-list check above does not)
    snap.first = getattr(snap, "first", snap.config)  # what the private copy was filled with
    snap.config = written
    snap.signature = loop_paths.config_signature(snap.top)
    return False


BASES = {}  # specs repo -> the hash of its hooks and git folders without the config files, taken with its anchor


def moved(top, first, anchors):
    """Record a specs repo's anchor at the process's first look (with the hash of all but its config files) and say
    whether it has moved since. A change limited to the config files whose settings all pass the allow-list (another
    process wrote `branch.x.description`) is taken as the new anchor: the repo is not locked out for it."""
    import loop_paths
    if top not in anchors:
        anchors[top], BASES[top] = first, anchor_of(top, settings=False)
        return False
    if anchors[top] == first:
        return False
    if anchor_of(top, settings=False) != BASES.get(top) or loop_paths.config_refusal(top):
        return True
    anchors[top] = first
    return False


def base(snap, written):
    """Return the config bytes the private copy started from (what a command's own change is measured against). When
    another process changed the real config meanwhile and the command changed the file too, refuse: writing the
    command's whole file back would lose the other write."""
    if snap.word not in CONFIG_FILE_WORDS:
        return snap.skeleton()
    first = getattr(snap, "first", snap.config)
    if written.strip() and written != first and snap.config != first:
        raise NotSet(f"the config of {snap.top} changed while git {snap.word} ran, and the command changed it too; "
                     "nothing was applied: run it again.")
    return first
