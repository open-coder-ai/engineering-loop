"""Read one transcript safely, line by line, and the small helpers that read a row (run_trace's reader)."""
import datetime
import hashlib
import json
import os
import stat
import time

MAX_LINE = 8 * 1024 * 1024  # a row longer than this is not read
MAX_FILE = 1 << 30  # bytes read from one transcript
MAX_SECONDS = 300
MAX_NOTES = 50  # lines of not-read notes kept; the rest are counted


class Notes(list):
    """A list of lines that keeps the first MAX_NOTES and counts the rest."""

    more = 0

    def append(self, line):
        """Keep the line, or count it when the list is full."""
        if len(self) < MAX_NOTES:
            super().append(line)
        else:
            self.more += 1


class Cannot(Exception):
    """Something could not be read or checked; nothing is printed but the reason."""


def when(value):
    """Return a timestamp string as seconds since the epoch, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        return parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def digest(*parts):
    """Return a short digest of strings, to count equal calls without keeping their text."""
    return hashlib.blake2b("\0".join(p if isinstance(p, str) else p.hex() for p in parts).encode("utf-8", "replace"),
                           digest_size=16).digest()


def clock(seconds):
    """Return seconds since the epoch as HH:MM:SS in UTC, or ? when unknown."""
    if seconds is None:
        return "?"
    try:
        return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return "?"


def open_regular(path):
    """Return a non-blocking descriptor of a regular file that is not a link, or raise Cannot."""
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise Cannot(f"{path} is a link")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    except OSError as error:
        raise Cannot(f"cannot read {path}: {error.strerror}") from error
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise Cannot(f"{path} is not a regular file")
    return descriptor


def rows_of(path, deadline, skipped):
    """Yield (line number, row) for each JSON object line of a transcript; a line over MAX_LINE is noted in skipped."""
    with os.fdopen(open_regular(path), "rb") as handle:
        total = number = 0
        while True:
            line = handle.readline(MAX_LINE + 1)
            if not line:
                return
            number += 1
            total += len(line)
            if total > MAX_FILE:
                raise Cannot(f"{path} is over {MAX_FILE >> 20} MB")
            if time.monotonic() > deadline:
                raise Cannot(f"{path} was not read in {MAX_SECONDS} s")
            if len(line) > MAX_LINE:
                skipped.append(f"{path}:{number}: over {MAX_LINE >> 20} MB")
                while len(line) > MAX_LINE and not line.endswith(b"\n"):  # the skipped part counts toward both limits
                    line = handle.readline(MAX_LINE + 1)
                    total += len(line)
                    if total > MAX_FILE:
                        raise Cannot(f"{path} is over {MAX_FILE >> 20} MB")
                    if time.monotonic() > deadline:
                        raise Cannot(f"{path} was not read in {MAX_SECONDS} s")
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                skipped.append(f"{path}:{number}: not JSON")
                continue
            if isinstance(row, dict):
                yield number, row


def agent_of(path, root):
    """Return the agent a transcript belongs to: main, or the sub-agent file's name."""
    name = os.path.basename(path)[:-len(".jsonl")]
    return name if os.sep + "subagents" + os.sep in path.replace(root, "") else "main"


def parts_of(row):
    """Return the content parts of a row's message that are objects."""
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [part for part in content if isinstance(part, dict)] if isinstance(content, list) else []
