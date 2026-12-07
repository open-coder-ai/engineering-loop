"""List the deferral markers in a repository's tracked files with a status; it refuses nothing and never exits 1."""
import argparse
import os
import re
import stat
import subprocess
import sys
import time

from loop_md import GIT_SECONDS, MAX_BYTES, READ_SECONDS, console_replace, git, read_bounded, stop

ROW = re.compile(r"(?:#|//|--|<!--|/\*)[ \t]*loop-defer", re.IGNORECASE)
GRAMMAR = re.compile(r"^\s*(?:#|//|--|<!--)\s*loop-defer:\s*limit=(?P<limit>[^;]*);\s*trigger=(?P<trigger>[^;]*?)"
                     r"\s*(?:-->)?\s*$")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
STATUSES = ("ok", "no-trigger", "no-limit", "malformed")
BINARY_PROBE = 8 * 1024
RUN_SECONDS = 60
SAFE = ("-c", "core.fsmonitor=false")


def shown(text):
    """Return repository text with each control character written as \\xNN, so a row stays one line of fields."""
    return CONTROL.sub(lambda match: f"\\x{ord(match.group()):02x}", text)


def status(line):
    """Return (status, limit, trigger) for a row: the first of malformed, no-limit, no-trigger and ok that applies."""
    match = GRAMMAR.match(line)
    if not match:
        return "malformed", "", ""
    limit, trigger = match.group("limit").strip(), match.group("trigger").strip()
    return ("no-limit" if not limit else "no-trigger" if not trigger else "ok"), limit, trigger


def work_tree(repo):
    """Stop (exit 2) unless the folder is inside a git work tree."""
    try:
        result = subprocess.run(["git", "-C", repo, *SAFE, "rev-parse", "--is-inside-work-tree"], capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=GIT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is None or result.returncode != 0 or result.stdout.strip() != b"true":
        stop(f"cannot list: {repo} is not a git work tree")


def text_of(path):
    """Return (text, None) for a file read only for signals, or (None, why it was not read); never stops."""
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
        descriptor = os.open(path, flags)
    except OSError as error:
        return None, error.strerror
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return None, "not a regular file"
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
    work_tree(repo)
    names = git(repo, *SAFE, "ls-files", "-z")
    counts, unread = dict.fromkeys(STATUSES, 0), 0
    deadline = time.monotonic() + RUN_SECONDS
    for name in names:
        if time.monotonic() > deadline:
            text, why = None, "run deadline"
        else:
            text, why = text_of(os.path.join(repo, name))
        if text is None:
            unread += 1
            print(f"not read: {shown(name)}: {why}", file=sys.stderr)
            continue
        for number, line in rows(text):
            found, limit, trigger = status(line)
            counts[found] += 1
            print(f"{shown(name)}:{number}\t{found}\t{shown(limit)}\t{shown(trigger)}")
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
