"""Markdown helpers shared by the engineering-loop check scripts."""
import contextlib
import os
import re
import select
import shlex
import stat
import sys
import tempfile
import time
import unicodedata

import records_looked
# ruff: noqa: F401
# every name the scripts and tests took from loop_md before its split still comes from here
from gate_base_files import remove_waiting, replace_waiting  # noqa: F401  (project_run takes remove_waiting here)
from loop_md_base import (GIT_SECONDS, MISSING_SIGNS, NO_GIT, GitMissing, _say_git_missing, git_failed,
                          missing_object, shown, stop)
from loop_md_git import (BUILD_OUTPUT_FILE, LAZY_MISSING, MAX_GIT_BYTES, PLAIN_REVISION,
                         build_output_patterns, cannot_check_missing, git, is_build_output, read, run_git,
                         tracked_at, unborn_index, untracked)
from loop_md_gitenv import (KEPT_LOCATION, KEPT_SETTINGS, NO_CONTENT, NO_SIGNING, PATCH_VERBS,
                            PROGRAM_KEY, READ, filters_off, inside, kept_setting, no_programs, read_env)
from loop_md_text import (BLOCK_START, ID_LIKE, REQUIREMENT_ID, _CELL_SPLIT, _DASH_CELL, copies_wording,
                          fence_marker, malformed_ids, normalise, requirement_rows, row_cells, section,
                          table_rows)

WINDOWS = os.name == "nt"
MAX_BYTES = 2 * 1024 * 1024
READ_SECONDS = 5


def console_replace():
    """Make stdout and stderr write UTF-8 (a Windows pipe is the ANSI code page, which would turn the stamp line's `·`
    into a byte the next reader decodes as U+FFFD), a character it cannot encode as `?`, never a crash."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def stdin_text():
    """Return stdin decoded as UTF-8, a BOM dropped and a bad byte made U+FFFD, whatever the console's code page."""
    raw = getattr(sys.stdin, "buffer", None)
    return raw.read().decode("utf-8-sig", errors="replace") if raw else sys.stdin.read()


def split_command(text, windows=None):
    """Split a command line into words; on Windows a backslash stays in the word, and outer quotes are dropped."""
    if not (WINDOWS if windows is None else windows):
        return shlex.split(text)
    words = shlex.split(text, posix=False)
    return [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word for word in words]


def command_value(argv, windows=None):
    """Return argv as a value that split_command reads back as argv: single quotes on Windows, shlex.quote elsewhere.

    On Windows an argument that needs quoting and holds both kinds of quote has no spelling split_command reads back:
    ValueError."""
    if not (WINDOWS if windows is None else windows):
        return " ".join(shlex.quote(part) for part in argv)
    # single quotes: Windows PowerShell 5.1 strips double quotes from a native command's argument. An empty argument,
    # one with a space, and one that starts with a quote are wrapped (split_command takes a word that starts and ends
    # with one quote kind as quoted); one holding both quote kinds has no wrapper split_command reads back: refused.
    return " ".join(windows_word(part) for part in argv)


def windows_word(part):
    """Return one argument as a word split_command reads back whole on Windows; ValueError for one it cannot."""
    if part and not re.search(r"\s", part) and part[0] not in "\"'":
        return part
    if "'" not in part:
        return f"'{part}'"
    if '"' not in part:
        return f'"{part}"'
    raise ValueError(f"cannot write {part!r} as one argument: it needs quoting and holds both kinds of quote")


def shell_command(argv, windows=None):
    """Return argv as one line that runs as printed: POSIX quoting, or on Windows a PowerShell call with `&`."""
    if not (WINDOWS if windows is None else windows):
        return " ".join(shlex.quote(part) for part in argv)
    quoted = [part if re.fullmatch(r"[\w./:\\=+-]+", part) else "'" + part.replace("'", "''") + "'" for part in argv]
    return "& " + " ".join(quoted)


def read_bounded(descriptor):
    """Return up to MAX_BYTES + 1 bytes from an open descriptor, or None when no data comes within READ_SECONDS.

    The descriptor is non-blocking: a pipe or device whose writer stalls is waited for with select, never blocked on.
    """
    chunks, size, deadline = [], 0, time.monotonic() + READ_SECONDS
    while size <= MAX_BYTES:
        try:
            chunk = os.read(descriptor, min(1 << 20, MAX_BYTES + 1 - size))
        except BlockingIOError:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([descriptor], [], [], left)[0]:
                return None
            continue
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        if time.monotonic() > deadline and size <= MAX_BYTES:
            return None
    return b"".join(chunks)


class NotUtf8(UnicodeDecodeError):
    """The bytes of a file are not UTF-8 text; its message names the file. It stays a UnicodeDecodeError (a ValueError),
    so a caller that takes such bytes for a cut record or an unreadable one still catches it as before."""

    def __init__(self, path, error):
        super().__init__(error.encoding, error.object, error.start, error.end, error.reason)
        self.path = path

    def __str__(self):
        return f"cannot check {shown(self.path)}: it is not UTF-8 text ({super().__str__()}); save it as UTF-8"


def read_text(path):
    """Return the file's text; stop (cannot check) naming it when it is a directory, over 2 MB or gives no data in 5 s.

    Every caller needs the file for its verdict, so none skips an unreadable one. Any type but a directory is read, as
    before (a pipe, a device, /dev/stdin, a process substitution), but never past 2 MB and never waiting on a stalled
    writer: the descriptor is non-blocking and the whole read has a 5 s deadline. A FIFO nobody writes to reads as
    empty. CRLF and CR read as LF, as a text-mode open does; bytes that are not UTF-8 raise NotUtf8, a
    UnicodeDecodeError that names the file.
    """
    looked, data = records_looked.found(path) if isinstance(path, str) else (False, None)
    if data is None:
        data = bytes_there(path, looked)
    if data is None:
        stop(f"cannot check {shown(path)}: no data within {READ_SECONDS} s")
    if len(data) > MAX_BYTES:
        stop(f"cannot check {shown(path)}: it is over {MAX_BYTES // 1024 // 1024} MB")
    try:
        return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as error:
        raise NotUtf8(path, error) from None


def bytes_there(path, looked=False):
    """Return what read_text reads of a file, None when it gave no data in time. `looked`: a look at the loop's records
    found no such file, so one that lies there now is not read."""
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        if looked:
            raise FileNotFoundError(2, "No such file or directory", path)
        descriptor = os.open(path, flags)
    except OSError as error:
        if os.name == "nt" and os.path.isdir(path):  # Windows refuses to open a folder: the same answer as elsewhere
            stop(f"cannot check {shown(path)}: it is a directory")
        stop(f"cannot read {shown(path)}: {error.strerror}")
    try:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            stop(f"cannot check {shown(path)}: it is a directory")
        return read_bounded(descriptor)
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    finally:
        os.close(descriptor)


def read_text_or_stop(path):
    """Return read_text(path); a file that is not UTF-8 stops the command (exit 2) naming it, with no traceback."""
    try:
        return read_text(path)
    except NotUtf8 as error:
        stop(str(error))


def write_atomic(path, text):
    """Write a text file whole or not at all: a temporary file beside it, then a rename over it."""
    folder = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.chmod(temporary, stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else 0o644)
        replace_waiting(temporary, path)  # another run may be reading it
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise


def clean_text(text):
    """Return text with control, format, surrogate, private-use and line-break characters escaped as ?."""
    escaped = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
    return "".join("?" if unicodedata.category(char) in escaped else char for char in str(text))
