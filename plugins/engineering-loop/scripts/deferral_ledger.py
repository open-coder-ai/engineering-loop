"""List the deferral markers in a repository's tracked files with a status; it refuses nothing and never exits 1."""
import argparse
import os
import re
import stat
import subprocess
import sys
import time
import unicodedata

import loop_paths
from loop_md import GIT_SECONDS, MAX_BYTES, READ_SECONDS, console_replace, git, read_bounded, read_env, stop

ROW = re.compile(r"(?:#|//|--|<!--|/\*)[ \t]*loop-defer", re.IGNORECASE)
GRAMMAR = re.compile(r"\s*(?:#|//|--|<!--)\s*loop-defer:\s*limit=([^;]*);\s*trigger=([^;]*)\Z")
NOT_PLAIN = re.compile(r"[^\x20-\x7e]")
HIDDEN = ("Cc", "Cf", "Zl", "Zp")
ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
OCTAL = re.compile(r"[0-3][0-7]{2}")
STATUSES = ("ok", "no-trigger", "no-limit", "malformed")
BINARY_PROBE = 8 * 1024
MAX_LINE = 4096
RUN_SECONDS = 60
SAFE = ("-c", "core.fsmonitor=false", "-c", "core.quotePath=true")


def escape(match):
    """Return a hidden character (control, format, line or paragraph separator) as \\xNN or \\uNNNN."""
    char = match.group()
    if unicodedata.category(char) not in HIDDEN:
        return char
    return f"\\x{ord(char):02x}" if ord(char) < 0x100 else f"\\u{ord(char):04x}" if ord(char) < 0x10000 else \
        f"\\U{ord(char):08x}"


def shown(text):
    """Return repository text with each hidden character escaped, so a row stays one line that reads as it is."""
    return NOT_PLAIN.sub(escape, text)


def name_shown(name):
    """Return a file name (bytes) as printable text: a byte that is not UTF-8 as \\xNN, hidden characters escaped."""
    return shown(name.decode("utf-8", errors="backslashreplace"))


def trailing(tail):
    """Return the trigger text: trailing whitespace, then one closing -->, then whitespace again trimmed, as the note's
    lazy `[^;]*?` followed by `\\s*(?:-->)?\\s*$` reads it, in linear time."""
    tail = tail.rstrip()
    return (tail[:-3] if tail.endswith("-->") else tail).strip()


def status(line):
    """Return (status, limit, trigger) for a row: the first of malformed, no-limit, no-trigger and ok that applies."""
    match = GRAMMAR.match(line) if len(line) <= MAX_LINE else None
    if not match:
        return "malformed", "", ""
    limit, trigger = match.group(1).strip(), trailing(match.group(2))
    return ("no-limit" if not limit else "no-trigger" if not trigger else "ok"), limit, trigger


def unquote(text):
    """Return the bytes of a name git printed with core.quotePath (C-style quoted when not plain ASCII)."""
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        return text.encode("utf-8")
    body, out, index = text[1:-1], bytearray(), 0
    while index < len(body):
        char = body[index]
        if char != "\\":
            out += char.encode("utf-8")
            index += 1
        elif body[index + 1:index + 2] in ESCAPES:
            out.append(ESCAPES[body[index + 1]])
            index += 2
        elif OCTAL.fullmatch(body[index + 1:index + 4]):
            out.append(int(body[index + 1:index + 4], 8))
            index += 4
        else:
            raise ValueError(f"git printed a name it did not quote as expected: {text}")
    return bytes(out)


def work_tree(repo):
    """Return the real path of the folder named (bytes), the bound of every read; stop (exit 2) outside a work tree.

    The bound is the folder the caller named, never git's idea of the top: the scanned repository's own config
    (core.worktree) sets that, and could set it to / .
    """
    try:
        result = loop_paths.run_in(repo, [*SAFE, "rev-parse", "--is-inside-work-tree"], env=read_env(repo),
                                   capture_output=True, stdin=subprocess.DEVNULL, timeout=GIT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired, loop_paths.NotSet):
        result = None
    if result is None or result.returncode != 0 or result.stdout.strip() != b"true":
        stop(f"cannot list: {repo} is not a git work tree")
    return os.path.realpath(os.fsencode(repo))


def tracked(repo):
    """Return the tracked names under the folder (bytes), each once, through loop_md.git's caps.

    The listing never expands a sparse index (a sparse folder is listed as itself) and never fetches a missing object,
    so no remote command or URL in the repository's own config runs.
    """
    lines = "\n".join(git(repo, *SAFE, "ls-files", "--sparse")).split("\n")
    return list(dict.fromkeys(unquote(line) for line in lines if line))


def outside(top, full, name, parents):
    """Say whether a tracked name can reach a file outside the folder named: absolute, a .. part or a linked folder.

    parents caches the resolved folder of each name's folder, so 200,000 names in a few folders resolve a few times.
    """
    parts = re.split(rb"[\\/]", name) if os.name == "nt" else name.split(b"/")
    if os.path.isabs(name) or name.startswith(b"/") or b".." in parts:
        return True
    folder = os.path.dirname(full)
    if folder not in parents:
        parents[folder] = os.path.realpath(folder)
    parent = parents[folder]
    return parent != top and not parent.startswith(top.rstrip(os.sep.encode()) + os.sep.encode())


def can_open_below():
    """Say whether this platform can open a path one folder at a time from a folder descriptor, following no link."""
    return all(hasattr(os, flag) for flag in ("O_DIRECTORY", "O_NOFOLLOW")) and os.open in os.supports_dir_fd


def open_below(top, name, flags):
    """Open a tracked name below the folder top, one folder at a time from a descriptor, following no link anywhere.

    A folder swapped for a link after outside() looked at it fails here (ELOOP or ENOTDIR) instead of being read.
    """
    folder = os.open(top, os.O_RDONLY | os.O_DIRECTORY)
    try:
        *folders, last = name.split(b"/")
        for part in folders:
            deeper = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
            os.close(folder)
            folder = deeper
        return os.open(last, flags | os.O_NOFOLLOW, dir_fd=folder)
    finally:
        os.close(folder)


def text_of(path, top, name):
    """Return (text, None) for a file read only for signals, or (None, why it was not read); never stops.

    The lstat on the path only skips a link, pipe, device or large file cheaply; what is read is decided on the
    descriptor open_below returns, so a swap between the two reads nothing outside top.
    """
    try:
        info = os.lstat(path)
    except OSError as error:
        return None, error.strerror
    if not stat.S_ISREG(info.st_mode):
        return None, "not a regular file"
    if info.st_size > MAX_BYTES:
        return None, f"over {MAX_BYTES // 1024 // 1024} MB"
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = open_below(top, name, flags)
    except OSError as error:
        return None, error.strerror
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            return None, "not a regular file"
        if info.st_size > MAX_BYTES:
            return None, f"over {MAX_BYTES // 1024 // 1024} MB"
        data = read_bounded(descriptor)
    except OSError as error:
        return None, error.strerror
    finally:
        os.close(descriptor)
    if data is None:
        return None, f"no data within {READ_SECONDS} s"
    if len(data) > MAX_BYTES:
        return None, f"over {MAX_BYTES // 1024 // 1024} MB"
    if b"\0" in data[:BINARY_PROBE]:
        return None, "binary"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not UTF-8"
    return text.replace("\r\n", "\n").replace("\r", "\n"), None


def rows(text):
    """Yield (line number, line) for each line where a comment opener is followed by the token."""
    if not ROW.search(text):
        return
    for number, line in enumerate(text.split("\n"), 1):
        if ROW.search(line):
            yield number, line


def ledger(repo):
    """Print one row per marker in the repo's tracked files and the summary line; return 0."""
    if not can_open_below():
        stop("cannot list: this platform cannot open a file without following links (no dir_fd), so nothing is read")
    os.environ["GIT_NO_LAZY_FETCH"] = "1"
    top = work_tree(repo)
    base = os.fsencode(repo)
    counts, unread, parents = dict.fromkeys(STATUSES, 0), 0, {}
    deadline = time.monotonic() + RUN_SECONDS
    for name in tracked(repo):
        full = os.path.join(base, name)
        if time.monotonic() > deadline:
            text, why = None, "run deadline"
        elif outside(top, full, name, parents):
            text, why = None, "outside the work tree"
        else:
            text, why = text_of(full, top, name)
        for number, line in rows(text or ""):
            if time.monotonic() > deadline:
                text, why = None, f"run deadline at line {number}"
                break
            found, limit, trigger = status(line)
            counts[found] += 1
            print(f"{name_shown(name)}:{number}\t{found}\t{shown(limit)}\t{shown(trigger)}")
        if text is None:
            unread += 1
            print(f"not read: {name_shown(name)}: {why}", file=sys.stderr)
    total = sum(counts.values())
    parts = ", ".join(f"{name} {counts[name]}" for name in STATUSES)
    print(f"markers: {total} ({parts}); not read: {unread}")
    return 0


def main():
    """Run the list subcommand; exit 0 whenever it listed, 2 for a usage error or a failed listing."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="list every deferral marker with its status (ok, no-trigger, no-limit, "
                             "malformed) and a summary line")
    listing.add_argument("repo", nargs="?", default=".", help="a folder in a git work tree (default: the current one)")
    args = parser.parse_args()
    try:
        return ledger(args.repo)
    except (OSError, ValueError) as error:
        stop(f"cannot list: {error}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
