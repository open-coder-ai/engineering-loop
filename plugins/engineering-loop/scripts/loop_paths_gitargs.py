"""Read a git argv: which commands read, which write the index, and the clone and transport words."""
import os
import re
import struct
from loop_paths_kept import kept_by_bytes, outside_a_repo  # noqa: F401  (loop_paths takes them from here)


VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--exec-path",
                 "--attr-source")

CLONE_VALUES = ("-b", "--branch", "--depth", "-o", "--origin", "--reference", "--reference-if-able", "--template",
                "--config", "-c", "--filter", "-j", "--jobs", "--separate-git-dir", "--shallow-since",
                "--shallow-exclude", "-u", "--upload-pack", "--server-option", "--bundle-uri", "--ref-format")


LONG_CLONE_VALUES = [name for name in CLONE_VALUES if name.startswith("--")]


def takes_value(word):
    """Say whether a `git clone` option takes its value as the next argument: one of CLONE_VALUES, or a long option
    cut short to an abbreviation only one of them starts with (`--orig` for `--origin`), as git accepts it."""
    if word in CLONE_VALUES:
        return True
    return word.startswith("--") and "=" not in word and len(word) > 3 and sum(
        name.startswith(word) for name in LONG_CLONE_VALUES) == 1


def clone_destination(argv, folder):
    """Return the folder a `git clone` argv writes into (made absolute from `folder`), or None."""
    at = 1
    while at < len(argv) and str(argv[at]).startswith("-"):
        word = str(argv[at])
        at += 2 if word in VALUE_OPTIONS else 1  # `--config-env` and `--namespace` take a value too
    if at >= len(argv) or argv[at] != "clone":
        return None
    rest, positional, skip = argv[at + 1:], [], False
    for word in rest:
        word = str(word)
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = takes_value(word)
        else:
            positional.append(word)
    return os.path.join(folder, positional[-1]) if len(positional) >= 2 else None


def git_target(argv, cwd):
    """Return (folder git acts in, the subcommand) for a git argv."""
    folder, at = os.path.abspath(cwd or os.getcwd()), 1
    while at < len(argv) and str(argv[at]).startswith("-"):
        word = str(argv[at])
        if word == "-C" and at + 1 < len(argv):
            folder = os.path.join(folder, str(argv[at + 1]))
        at += 2 if word in VALUE_OPTIONS else 1
    return folder, (str(argv[at]) if at < len(argv) else "")

TRANSPORTS = "https:ssh"  # GIT_ALLOW_PROTOCOL of the loop's git: no local or file:// remote (its hooks run here)

# a missing object is never fetched from the remote the repo's config names; git's messages are English, so a caller
# that reads them (loop_md.cannot_check_missing) is not fooled by a translation
NO_LAZY_FETCH = {"GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C", "LANGUAGE": "C"}

# archive contacts a remote only with --remote (git_transports)
CONTACTS = ("clone", "fetch", "pull", "push", "ls-remote", "remote", "submodule", "archive", "fetch-pack", "send-pack")

LOCAL_ONLY = {**NO_LAZY_FETCH, "GIT_ALLOW_PROTOCOL": ""}  # and no transport at all: git before 2.45 ignores the first

# `url.<base>.insteadOf` and `pushInsteadOf` rewrite a remote's address to <base>: the key's own <base> is the address
REWRITES = re.compile(r"^url\.(.+)\.(?:insteadof|pushinsteadof)$", re.IGNORECASE)

REMOTE_VALUES = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|branch\..+\.(?:remote|pushremote)|remote\.pushdefault"
                           r"|url\..+\.(?:insteadof|pushinsteadof))$", re.IGNORECASE)

ERE_REMOTE_VALUES = (r"^(remote\..+\.(url|pushurl)|branch\..+\.(remote|pushremote)|remote\.pushdefault"
                     r"|url\..+\.(insteadof|pushinsteadof))$")

SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")

SCP = re.compile(r"^[^/\\:]+:")


def local_path(word, base):
    """Return the real path a remote address names when it is a local path or file:// URL, else None."""
    if word.startswith("file://"):
        word = word[len("file://"):]  # git keeps a `?query` or `#fragment` in the path, so does this
        word = word[word.index("/"):] if "/" in word else word
        return os.path.realpath(os.path.join(base, word))
    if SCHEME.match(word) or (SCP.match(word) and not re.match(r"^[A-Za-z]:[\\/]", word)):
        return None
    if os.sep not in word and "/" not in word and not word.startswith("."):
        return None  # a remote's name
    return os.path.realpath(os.path.join(base, word))


def is_empty_folder(path):
    """Say whether a path is an existing folder with nothing in it."""
    try:
        return os.path.isdir(path) and not os.listdir(path)
    except OSError:
        return False


def is_git_entry(path):
    """Return whether a `.git` entry is a gitfile or a git folder, a folder holding anything named HEAD (a pipe there is
    refused when the snapshot is taken, not passed over): an empty `.git` is passed over, as git does (and says
    "not a git repository")."""
    return os.path.islink(path) or os.path.isfile(path) or os.path.lexists(os.path.join(path, "HEAD"))


def work_top(folder):
    """Return the real top of the work tree a folder is in (the nearest parent holding a .git entry), None when none."""
    here = os.path.realpath(folder)
    while True:
        if is_git_entry(os.path.join(here, ".git")):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent

NEUTRAL_DIFF_OPTIONS = ("--no-ext-diff", "--no-textconv", "--no-color")  # the loop's own, ahead of any other option

HEX_ID = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")

# Every option a diff may carry for the exemption below, none of which takes its value as the next argument: any other
# option (`--src-prefix <id>`, `-U <id>`) could swallow a full id, which is then no revision.
KNOWN_DIFF_OPTIONS = frozenset({"--stat", "--name-only", "--name-status", "--numstat", "--shortstat", "--summary",
                                "--raw", "-p", "-u", "--patch", "--no-patch", "--quiet", "--exit-code", "--check",
                                "--binary", "--full-index", "--no-abbrev", "--no-renames", "-M", "-C", "-z", "--cached",
                                "--staged"})

KNOWN_DIFF_JOINED = re.compile(r"^(?:--(?:src-prefix|dst-prefix|diff-filter|abbrev|line-prefix|unified)=.*|-U\d+)$")


def reads_no_work_tree(argv, word):
    """Return whether a `git diff` provably never looks into a work tree, so a gitlink in the index cannot make it run
    `git status` in a nested repository: `--cached` or `--staged`, or exactly two full commit ids, in an argv whose
    every option is a known one that takes no separate value (a `--` pathspec may follow). `--raw` is no proof:
    `diff --raw` and `diff --raw HEAD` compare against the work tree."""
    if word != "diff" or word not in argv:
        return False
    rest = [str(item) for item in argv[argv.index(word) + 1:] if str(item) not in NEUTRAL_DIFF_OPTIONS]
    before = rest[:rest.index("--")] if "--" in rest else rest  # what follows `--` is a pathspec, never an option
    options = [item for item in before if item.startswith("-")]
    if any(item not in KNOWN_DIFF_OPTIONS and not KNOWN_DIFF_JOINED.match(item) for item in options):
        return False
    if any(item in ("--cached", "--staged") for item in options):
        return True
    revisions = [item for item in before if not item.startswith("-")]
    return len(revisions) == 2 and all(HEX_ID.match(item) for item in revisions)

READERS = frozenset({"status", "diff", "log", "show", "rev-parse", "rev-list", "ls-files", "ls-tree", "cat-file",
                     "diff-tree", "diff-files", "diff-index", "for-each-ref", "merge-base", "show-ref", "describe",
                     "var", "check-ignore", "check-ref-format", "hash-object", "name-rev", "blame", "grep", "shortlog",
                     "count-objects", "verify-commit", "ls-remote", "fsck"})

INDEX_WRITERS = frozenset({"add", "commit", "checkout", "switch", "restore", "reset", "rm", "mv", "merge", "pull",
                           "rebase", "cherry-pick", "revert", "stash", "apply", "am", "read-tree", "update-index"})

MOVERS = frozenset({"checkout", "switch", "restore", "reset", "merge", "pull", "rebase", "cherry-pick", "revert", "am"})

SYMBOLIC_READ_OPTIONS = ("-q", "--quiet", "--short", "--recurse", "--no-recurse")

RESET_MODES = ("--soft", "--mixed", "--hard", "--merge", "--keep")


def writes_index(word, argv):
    """Return whether a command may take git's `index.lock`: the index-changing ones, less `reset --soft`, which never
    writes the index. The mode is the one git takes: the last of --soft, --mixed, --hard, --merge, --keep before a `--`
    (nothing after it is an option; `--so` is `--soft`). A `merge` that turns out to change nothing is not told apart
    from one that writes, so a real lock refuses it as well (the limit is in the rules)."""
    if word not in INDEX_WRITERS:
        return False
    if word != "reset" or word not in argv:
        return True
    rest = [str(item) for item in argv[argv.index(word) + 1:]]
    options = rest[:rest.index("--")] if "--" in rest else rest
    mode = None
    for item in options:
        for name in RESET_MODES:
            if item == name or (len(item) >= 4 and name.startswith(item) and item.startswith("--")):
                mode = name
    return mode != "--soft"


def is_read_form(word, argv):
    """Return whether this command cannot write: a reader, or the read form of `symbolic-ref` (one name and no -d or
    -m: `symbolic-ref HEAD`, `-q`, `--short`; whatever follows a `--` is a name, never an option)."""
    if word in READERS:
        return True
    if word != "symbolic-ref" or word not in argv:
        return False
    rest = [str(item) for item in argv[argv.index(word) + 1:]]
    options, names = (rest[:rest.index("--")], rest[rest.index("--") + 1:]) if "--" in rest else (rest, [])
    if any(item not in SYMBOLIC_READ_OPTIONS for item in options if item.startswith("-")):
        return False
    names = [item for item in options if not item.startswith("-")] + names
    return len(names) == 1


def scan_index(data, hash_length=20):
    """Return (has a gitlink, has an unmerged path, read to the end) of git's index bytes (versions 2 to 4; the hash is
    20 bytes, 32 in a sha256 repository). A gitlink is a nested repository's commit: the commands that refresh the index
    would run `git status` inside it, with that repository's own config. An unmerged path (a stage over 0) is a
    conflict. An index it cannot read to the end says so: it is never taken for a conflict or for clean."""
    if data[:4] != b"DIRC" or len(data) < 12:
        return False, False, not data
    version, count = struct.unpack(">II", data[4:12])
    position, gitlink, unmerged, flag_at = 12, False, False, 40 + hash_length
    try:
        for _ in range(count):
            mode, = struct.unpack(">I", data[position + 24:position + 28])
            flags, = struct.unpack(">H", data[position + flag_at:position + flag_at + 2])
            gitlink = gitlink or mode >> 12 == 0o16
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
            return gitlink, unmerged, False
    except (struct.error, IndexError, ValueError):
        return gitlink, unmerged, False
    return gitlink, unmerged, True


def address_named(key, value):
    """Return the address a remote setting names: the value, or for `url.<base>.insteadOf` the <base> it rewrites to."""
    rewrite = REWRITES.match(key)
    return rewrite.group(1) if rewrite else value


def option_addresses(argv, at):
    """Return the addresses a git argv names with an option instead of a positional word: `--repo` (or an unambiguous
    abbreviation of at least `--rep`) of a push, with its value joined or separate, and a remote setting given on the
    command line (`-c` and `--config` before or after the verb, `--config=`). `at` is the verb's index."""
    found, words, skip = [], [str(word) for word in argv], False
    for index, word in enumerate(words):
        if skip:
            skip = False
            found.append(word)
            continue
        name, joined, value = word.partition("=")
        if index > at and name.startswith("--rep") and "--repo".startswith(name):
            if joined:
                found.append(value)
            skip = not joined
        elif word in ("-c", "--config") and index + 1 < len(words):
            key, _, setting = words[index + 1].partition("=")
            if REMOTE_VALUES.match(key):
                found.append(address_named(key, setting))
        elif name == "--config" and joined:
            key, _, setting = value.partition("=")
            if REMOTE_VALUES.match(key):
                found.append(address_named(key, setting))
    return found


def alternates_value(path):
    """Return a path as one entry of GIT_ALTERNATE_OBJECT_DIRECTORIES. The list splits at the path separator (`:`, or
    `;` on Windows), so an entry that holds one, or starts with a double quote, is written the way git reads it: in
    double quotes, with a backslash before a backslash or a quote."""
    if os.pathsep not in path and not path.startswith('"'):
        return path
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'
