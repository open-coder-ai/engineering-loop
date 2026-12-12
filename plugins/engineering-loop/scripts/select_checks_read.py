"""Read a file for select_checks: capped at 2 MB, never through a link out of the checkout, never blocking."""
import os
import select
import stat
import time

from loop_md import stop

MAX_BYTES = 2 * 1024 * 1024
READ_SECONDS = 5


class NotRead(Exception):
    """A file that is a link, not a regular file or unreadable; the text says why."""



ROOTS = []


def inside(path, roots):
    """Say whether a resolved path lies in or under one of the folders."""
    return any(os.path.commonpath([path, root]) == root for root in roots)


def read_stream(descriptor):
    """Return up to 2 MB + 1 byte from a non-blocking descriptor; raise NotRead when no data comes within 5 s."""
    chunks, total, deadline = [], 0, time.monotonic() + READ_SECONDS
    while total <= MAX_BYTES:
        try:
            chunk = os.read(descriptor, min(1 << 20, MAX_BYTES + 1 - total))
        except BlockingIOError:
            wait = deadline - time.monotonic()
            if wait <= 0:
                raise NotRead(f"no data within {READ_SECONDS} s") from None
            select.select([descriptor], [], [], wait)
            continue
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


def read_capped(path, anywhere=False):
    """Return (bytes, beyond_cap) for a regular file, reading at most 2 MB; raise NotRead when it is not one.

    A symbolic link is followed only when its resolved target lies under the link's own folder or a registered root,
    and the target is then opened with the same checks; the descriptor, not the path, says whether it is regular.
    Only the last name is refused as a link by the open itself, and nothing re-checks containment after the open.

    A file the user named on the command line (`anywhere`) is opened as given, through any link: a folder is
    refused, and any other kind (a pipe from process substitution, /dev/stdin, /dev/null) is read through a
    non-blocking loop of at most 2 MB + 1 byte and 5 s. A pipe with no writer reads empty; one whose writer
    sends nothing gives NotRead after 5 s.
    """
    if os.path.islink(path) and not anywhere:
        target = os.path.realpath(path)
        roots = [os.path.realpath(os.path.dirname(os.path.abspath(path))), *ROOTS]
        if not inside(target, roots):
            raise NotRead("a symbolic link to a file outside the checkout")
        path = target
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    flags |= 0 if anywhere else getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        raise NotRead(error.strerror or "cannot be opened") from error
    try:
        mode = os.fstat(descriptor).st_mode
        if stat.S_ISDIR(mode) or not (anywhere or stat.S_ISREG(mode)):
            raise NotRead("a folder" if stat.S_ISDIR(mode) else "not a regular file")
        if stat.S_ISREG(mode) or not hasattr(select, "poll"):
            with os.fdopen(descriptor, "rb", closefd=False) as handle:
                data = handle.read(MAX_BYTES + 1)
        else:
            data = read_stream(descriptor)
    except OSError as error:
        raise NotRead(error.strerror or "cannot be read") from error
    finally:
        os.close(descriptor)
    return data[:MAX_BYTES], len(data) > MAX_BYTES


def read_text(path, explicit=False):
    """Return a file's text; stop (cannot check) naming it when it is not a regular file, or over 2 MB, or not UTF-8.

    A file the user named on the command line (`explicit`) may be a link to a regular file anywhere.

    CRLF and CR read as LF, as a text-mode open does.
    """
    try:
        data, beyond = read_capped(path, explicit)
    except NotRead as error:
        stop(f"cannot check {path}: {error}")
    if beyond:
        stop(f"cannot check {path}: it is over {MAX_BYTES // 1024 // 1024} MB")
    return decode(path, data).replace("\r\n", "\n").replace("\r", "\n")


def decode(path, data):
    """Return bytes as UTF-8 text, stopping with the file's name when they are not."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        stop(f"cannot read {path}: {error.reason}")
