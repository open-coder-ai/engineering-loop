"""Name the files of a git folder a snapshot carries, and read and write below an open folder."""
import os
import re
import uuid
import loop_paths_below as below
from loop_paths_below import OPEN_DIR
from loop_paths_files import NotSet


GITLINK_WORDS = frozenset({"status", "diff", "add", "commit", "stash", "reset", "checkout", "switch", "restore", "rm",
                           "mv", "merge", "pull"})

# commands that need the settings as the repo's own file (`branch -m` moves a branch's section, as does
# `--unset-upstream`)
CONFIG_FILE_WORDS = frozenset({"remote", "config", "gh", "branch"})

UNSUPPORTED = frozenset({"worktree", "submodule", "gc", "maintenance", "repack", "prune", "stash", "bisect", "replace",
                         "filter-branch"})

IN_PROGRESS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
               "sequencer")

LOOSE = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{38,62}$")

PACKED = re.compile(r"^pack/pack-[0-9a-f]{40,64}\.(?:pack|idx|rev|bitmap|mtimes|promisor)$")

SNAP_FILES = ("HEAD", "packed-refs", "index", "shallow")

SHARED = re.compile(r"^sharedindex\.(?:[0-9a-f]{40}|[0-9a-f]{64})$")  # the base a split index names, in the git folder

SHARED_LIMIT = 16  # the shared indexes the snapshot carries (git keeps a few until they expire); more is refused


def in_git_folder(rel):
    """Return whether a file of the snapshot belongs to the worktree's own git folder (HEAD, the index and the shared
    indexes of a split index), not to the common one."""
    return rel in ("HEAD", "index", "ORIG_HEAD", "FETCH_HEAD", "logs/HEAD") or bool(SHARED.match(rel))


def shared_names(folder, shown):
    """Return the names of the shared indexes in an open git folder, refusing (NotSet) more than SHARED_LIMIT."""
    names = sorted(name for name in below.listdir(folder) if SHARED.match(name))
    if len(names) > SHARED_LIMIT:
        raise NotSet(f"{shown} holds {len(names)} shared indexes (the loop carries {SHARED_LIMIT}); no git runs on it.")
    return names

REF_FORBIDDEN = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")


class Part:
    """One folder or file name of a ref (git's own rules, `git check-ref-format`: no control character, space, ~ ^ : ?
    * [ or backslash, no `..` or `@{`, nothing that starts with a dot or ends with `.lock`) or of a git folder file."""

    @staticmethod
    def match(name):
        """Return whether a name is one the loop carries; every traversal form (`.`, `..`, a slash) is excluded."""
        return (bool(name) and not name.startswith(".") and not name.endswith(".lock") and "/" not in name
                and ".." not in name and "@{" not in name and REF_FORBIDDEN.search(name) is None)

PART = Part()


def ref_ok(name):
    """Return whether a full ref name (`refs/heads/x`) is valid as `git check-ref-format` has it: every component passes
    PART, no trailing dot, not the single `@`, at least two components."""
    parts = name.split("/")
    return len(parts) > 1 and name != "@" and not name.endswith(".") and all(PART.match(part) for part in parts)

HEAD_TEXT = re.compile(r"^(?:ref: (refs/(?:heads|remotes|tags)/[^\0\r\n]+)|([0-9a-f]{40}|[0-9a-f]{64}))(?:\r?\n)?$")

def open_below(parent, name):
    """Open a folder by name below an open folder, never following a link; NotSet when it is one (or not a folder)."""
    try:
        return below.open_child_dir(parent, name)
    except OSError as error:
        raise NotSet(f"{name} in the git folder is a link or not a folder ({error.strerror}); the loop carries only "
                     "plain folders and files of a git folder, so no git runs in it.") from error


def write_below(root, rel, data, shown):
    """Write a file (or delete it with data None) at a relative path below an open folder, through the folder
    descriptors one component at a time, never following a link."""
    names = rel.split("/")
    if rel.startswith("refs/") and not ref_ok(rel) or any(name in ("", ".", "..") for name in names):
        raise NotSet(f"{shown}/{rel} has a name the loop does not carry; nothing was written there.")
    chain = [root]
    try:
        for name in names[:-1]:
            if not PART.match(name):
                raise NotSet(f"{shown}/{rel} has a name the loop does not carry; nothing was written there.")
            try:
                below.mkdir(chain[-1], name, 0o755)
            except FileExistsError:
                pass
            chain.append(open_below(chain[-1], name))
        if not PART.match(names[-1]):
            raise NotSet(f"{shown}/{rel} has a name the loop does not carry; nothing was written there.")
        if data is None:
            try:
                below.unlink(chain[-1], names[-1])
            except FileNotFoundError:
                pass
            for depth in range(len(names) - 2, 1, -1):  # a folder the removal emptied goes too (refs/<kind> stays)
                try:
                    below.rmdir(chain[depth], names[depth])
                except OSError:
                    break
            return
        temporary = f".loop-{uuid.uuid4().hex[:10]}"
        descriptor = below.open_file(chain[-1], temporary, below.CREATE_FLAGS, 0o644)
        try:
            os.write(descriptor, data)
        finally:
            below.close(descriptor)
        below.rename(chain[-1], temporary, names[-1])
    finally:
        for descriptor in chain[1:]:
            below.close(descriptor)
