"""Name the files of a git folder a snapshot carries, and read and write below an open folder."""
import os
import re
import struct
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


def lost_found(word, argv):
    """Say whether this is `fsck` with --lost-found (git takes any prefix of it, from --l): it writes into the git
    folder, which the private copy cannot carry back. Whatever follows a `--` is a name."""
    if word != "fsck" or word not in argv:
        return False
    rest = [str(item) for item in argv[argv.index(word) + 1:]]
    options = rest[:rest.index("--")] if "--" in rest else rest
    return any(len(item) > 2 and "--lost-found".startswith(item) for item in options)


def unsupported(word, argv):
    """Say whether the loop does not run this git command on a private copy of the git folder: a word of UNSUPPORTED,
    or `fsck --lost-found`."""
    return word in UNSUPPORTED or lost_found(word, argv)


def walk_index(data, hash_length=20):
    """Return (the numbers of the entries that are gitlinks, has an unmerged path, read to the end, where the entries
    end) of git's index bytes (versions 2 to 4; the hash is 20 bytes, 32 in a sha256 repository)."""
    if data[:4] != b"DIRC" or len(data) < 12:
        return [], False, not data, 0
    version, count = struct.unpack(">II", data[4:12])
    position, links, unmerged, flag_at = 12, [], False, 40 + hash_length
    try:
        for number in range(count):
            mode, = struct.unpack(">I", data[position + 24:position + 28])
            flags, = struct.unpack(">H", data[position + flag_at:position + flag_at + 2])
            if mode >> 12 == 0o16:
                links.append(number)
            unmerged = unmerged or bool(flags & 0x3000)
            head = position + flag_at + 2 + (2 if flags & 0x4000 else 0)
            if version == 4:
                while data[head] & 0x80:  # the offset-encoded count of bytes dropped from the previous name
                    head += 1
                position = data.index(b"\0", head + 1) + 1
            else:
                length = flags & 0xFFF
                end = head + length if length < 0xFFF else data.index(b"\0", head)
                position = position + ((end - position + 8) & ~7)
        if position + hash_length > len(data):
            return links, unmerged, False, position
    except (struct.error, IndexError, ValueError):
        return links, unmerged, False, 0
    return links, unmerged, True, position


def scan_index(data, hash_length=20):
    """Return (has a gitlink, has an unmerged path, read to the end) of git's index bytes. A gitlink is a nested
    repository's commit: the commands that refresh the index would run `git status` inside it, with that repository's
    own config. An unmerged path (a stage over 0) is a conflict. An index it cannot read to the end says so: it is never
    taken for a conflict or for clean. Only the entries of this file count: for a split index see holds_gitlink."""
    links, unmerged, readable, _ = walk_index(data, hash_length)
    return bool(links), unmerged, readable


def ewah_bit(buffer, wanted):
    """Say whether bit number `wanted` is set in an EWAH bitmap given as its 64-bit words (git's: a run-length word,
    then its literal words; bits count from the lowest of each word)."""
    number, place = 0, 0
    while place < len(buffer):
        word = buffer[place]
        run, literal = (word >> 1) & 0xFFFFFFFF, word >> 33
        if wanted < number + 64 * run:
            return bool(word & 1)
        number += 64 * run
        if wanted < number + 64 * literal:
            return bool(buffer[place + 1 + (wanted - number) // 64] >> ((wanted - number) % 64) & 1)
        number += 64 * literal
        place += 1 + literal
    return False


def split_base(data, hash_length, position):
    """Return (the shared index's name, its deleted entries' bitmap words, its replaced entries' bitmap words) from the
    `link` extension of a split index's main file (extensions start at `position`); None when it holds none; a bad one
    raises ValueError."""
    end = len(data) - hash_length
    try:
        while position + 8 <= end:
            sign, size = data[position:position + 4], struct.unpack(">I", data[position + 4:position + 8])[0]
            if sign == b"link":
                at, bitmaps = position + 8 + hash_length, []
                for _ in range(2):  # the deleted entries, then the replaced ones
                    words, = struct.unpack(">I", data[at + 4:at + 8])
                    bitmaps.append(struct.unpack(f">{words}Q", data[at + 8:at + 8 + 8 * words]))
                    at += 8 + 8 * words + 4  # the bit count, the word count, the words, the last run-length position
                return f"sharedindex.{data[position + 8:position + 8 + hash_length].hex()}", *bitmaps
            position += 8 + size
    except struct.error as error:
        raise ValueError("bad link extension") from error
    return None


def holds_gitlink(data, hash_length, read, parent, shown):
    """Return (the index holds a gitlink, read to the end) for git's index bytes, a split index's shared index included.
    A split index keeps most entries in a shared index file of the git folder `parent` (read(parent, name, shown path)
    gives its bytes, None when it is not there); an entry of it counts unless the main file deletes or replaces it (a
    replacement is in the main file, which is read first). A split index whose shared index cannot be read, or whose
    link extension is bad, is not readable."""
    links, _, readable, position = walk_index(data, hash_length)
    if links or not readable:
        return bool(links), readable
    try:
        base = split_base(data, hash_length, position)
    except ValueError:
        return False, False
    if base is None:
        return False, True
    shared = read(parent, base[0], os.path.join(shown, base[0]))
    if shared is None:
        return False, False
    kept, _, readable, _ = walk_index(shared, hash_length)
    return any(not (ewah_bit(base[1], number) or ewah_bit(base[2], number)) for number in kept), readable
