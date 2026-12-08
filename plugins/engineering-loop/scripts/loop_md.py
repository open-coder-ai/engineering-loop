"""Markdown helpers shared by the engineering-loop check scripts."""
import contextlib
import fnmatch
import json
import os
import re
import select
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time

WINDOWS = os.name == "nt"
REQUIREMENT_ID = re.compile(r"^R\d+$")
ID_LIKE = re.compile(r"^(?:REQ|R)[-_.\s]?\d[\w.-]*$", re.IGNORECASE)
MAX_BYTES = 2 * 1024 * 1024
MAX_GIT_BYTES = 256 * 1024 * 1024
GIT_SECONDS = 120
LAZY_FETCH_OFF = "lazy fetching disabled"  # what git prints when GIT_NO_LAZY_FETCH stops it fetching a missing object
READ_SECONDS = 5
BUILD_OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_output.json")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_DASH_CELL = re.compile(r":?-+:?")
BLOCK_START = re.compile(r"^(?: {0,3}(?:#{1,6}(?:[ \t]|$)|>|[-+*](?:[ \t]|$)|\d{1,9}[.)](?:[ \t]|$)|`{3,}|~{3,}"
                         r"|<[A-Za-z/!?]|(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$)| {4}|\t)")


def stop(message):
    """Exit 2 with a message: the input could not be read, so nothing was checked."""
    print(f"error: {message}", file=sys.stderr)
    sys.exit(2)


def console_replace():
    """Make stdout and stderr print a character the console cannot encode as `?`, not crash on it."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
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
    """Return argv as a value that split_command reads back as argv: single quotes on Windows, shlex.quote elsewhere."""
    if not (WINDOWS if windows is None else windows):
        return " ".join(shlex.quote(part) for part in argv)
    # single quotes: Windows PowerShell 5.1 strips double quotes from a native command's argument
    return " ".join((("'" if "'" not in part else '"') + part + ("'" if "'" not in part else '"'))
                    if re.search(r"\s", part) else part for part in argv)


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


def read_text(path):
    """Return the file's text; stop (cannot check) naming it when it is a directory, over 2 MB or gives no data in 5 s.

    Every caller needs the file for its verdict, so none skips an unreadable one. Any type but a directory is read, as
    before (a pipe, a device, /dev/stdin, a process substitution), but never past 2 MB and never waiting on a stalled
    writer: the descriptor is non-blocking and the whole read has a 5 s deadline. A FIFO nobody writes to reads as
    empty. CRLF and CR read as LF, as a text-mode open does; bytes that are not UTF-8 raise UnicodeDecodeError.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        stop(f"cannot read {path}: {error.strerror}")
    try:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            stop(f"cannot check {path}: it is a directory")
        data = read_bounded(descriptor)
    except OSError as error:
        stop(f"cannot read {path}: {error.strerror}")
    finally:
        os.close(descriptor)
    if data is None:
        stop(f"cannot check {path}: no data within {READ_SECONDS} s")
    if len(data) > MAX_BYTES:
        stop(f"cannot check {path}: it is over {MAX_BYTES // 1024 // 1024} MB")
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def read_env():
    """Return the environment for a git read: os.environ with GIT_NO_LAZY_FETCH=1.

    In a partial clone a missing object makes git fetch it from the promisor remote, and the repo's own config names
    the command that fetch runs (remote.<name>.uploadpack, an ext:: URL), so a read would run it. A read never fetches.
    """
    return {**os.environ, "GIT_NO_LAZY_FETCH": "1"}


def git_failed(repo, command, message):
    """Stop (cannot check) for a failed git read, naming the cause when it may need an object it may not fetch.

    git says so ("lazy fetching disabled") on some versions; others print only the missing object, so any failure
    in a partial clone gets the same line, with git's own message at its end.
    """
    if LAZY_FETCH_OFF in message or partial_clone(repo):
        stop(f"cannot check {command}: this partial clone may lack an object it needs, and the loop's git reads never "
             "fetch one (a repo's config can make that fetch run a command); fetch the history yourself, for example "
             f"git fetch --refetch --no-filter origin, then run it again ({(message.splitlines() or [''])[-1]})")
    stop(f"{command}: {message}")


def partial_clone(repo):
    """Say whether a repo is a partial clone: extensions.partialClone is set or a remote is a promisor.

    `git clone --filter` marks the remote (remote.<name>.promisor=true); older clones set the extension.
    """
    for key in (r"^extensions\.partialclone$", r"^remote\..*\.promisor$"):
        result = subprocess.run(["git", "-C", repo, "config", "--get-regexp", key], capture_output=True,
                                check=False, timeout=GIT_SECONDS, env=read_env())
        values = [line.split(None, 1)[1:] for line in result.stdout.decode("utf-8", "replace").splitlines()]
        if any(value and value[0].strip().lower() not in ("", "false", "no", "off", "0") for value in values):
            return True
    return False


def git(repo, *args):
    """Return the NUL-separated names a git command prints as a list, or stop when git fails.

    Every caller needs the whole list for its verdict, so output over 256 MB or a run over 120 s stops (cannot check),
    never a shorter list. The caps are named in the message.
    """
    late = threading.Event()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=errors, env=read_env())

        def expire():
            late.set()
            process.kill()

        timer = threading.Timer(GIT_SECONDS, expire)
        timer.start()
        try:
            data = process.stdout.read(MAX_GIT_BYTES + 1)
            if len(data) > MAX_GIT_BYTES:
                process.kill()
        finally:
            timer.cancel()
            process.stdout.close()
            process.wait()
        errors.seek(0)
        message = errors.read().decode("utf-8", errors="replace").strip()
    command = f"git {' '.join(args)}"
    if len(data) > MAX_GIT_BYTES:
        stop(f"cannot check {command}: its output is over {MAX_GIT_BYTES // 1024 // 1024} MB")
    if late.is_set():
        stop(f"cannot check {command}: it took over {GIT_SECONDS} s")
    if process.returncode != 0:
        git_failed(repo, command, message)
    text = data.decode("utf-8", errors="replace")
    del data
    return [item for item in text.split("\0") if item]


def fence_marker(line, open_marker):
    """Return the fence marker a line opens (or closes, when one is open), else None; ``` and ~~~ only."""
    found = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
    if not found:
        return None
    marker, rest = found.groups()
    if open_marker is None:
        return None if marker[0] == "`" and "`" in rest else marker
    return marker if marker[0] == open_marker[0] and len(marker) >= len(open_marker) and not rest.strip() else None


def section(text, heading):
    """Return the lines under a '## heading' up to the next heading of the same or higher level; fences are skipped."""
    lines, inside, fence = [], False, None
    for line in text.splitlines():
        marker = fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
            if inside:
                lines.append(line)
            continue
        if fence:
            if inside:
                lines.append(line)
            continue
        if re.match(r"^#{1,2} ", line):
            inside = line.strip().lower() == f"## {heading}".lower()
            continue
        if inside:
            lines.append(line)
    return lines


def row_cells(line):
    """Return the cells of one table line, outer pipes dropped and an escaped pipe read as a pipe."""
    return [normalise(cell.replace("\\|", "|")) for cell in _CELL_SPLIT.split(line.strip().strip("|"))]


def table_rows(lines):
    """Return the cells of every table body row in the lines, skipping header and separator rows.

    As on GitHub: a separator row holds a pipe and as many cells of dashes as the line before it (the header, outer
    pipes optional); a body row needs no leading pipe, and the table runs on to a blank line or another block.
    """
    rows, seen_separator, header = [], False, None
    for line in lines:
        stripped = line.strip()
        if seen_separator and stripped and (stripped.startswith("|") or not BLOCK_START.match(line)):
            cells = row_cells(line)
            if not all(_DASH_CELL.fullmatch(cell) for cell in cells):
                rows.append(cells)
            continue
        seen_separator = False
        if header is not None and stripped and _CELL_SPLIT.search(stripped):
            cells = row_cells(line)
            if len(cells) == len(row_cells(header)) and all(_DASH_CELL.fullmatch(cell) for cell in cells):
                seen_separator, header = True, None
                continue
        # the header's cells are read only when the next line could be its separator row
        header = line if stripped and (stripped.startswith("|") or not BLOCK_START.match(line)) else None
    return rows


def normalise(cell):
    """Collapse runs of whitespace so line wrapping and padding do not count as a wording change."""
    return " ".join(cell.split())


def requirement_rows(text, heading):
    """Return (id, wording) for each requirement row of the table under the heading."""
    return [
        (cells[0], cells[1] if len(cells) > 1 else "")
        for cells in table_rows(section(text, heading))
        if REQUIREMENT_ID.match(cells[0])
    ]


def build_output_patterns():
    """Return (segment patterns, root patterns) from build_output.json, or stop when it is not that list."""
    try:
        with open(BUILD_OUTPUT_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        return list(data["segment_patterns"]), list(data["root_patterns"])
    except (OSError, ValueError, KeyError, TypeError):
        stop(f"{BUILD_OUTPUT_FILE} is not the build-output list")


def is_build_output(path, patterns=None, tracked=()):
    """Say whether a path is build output: a segment pattern at any depth, or a root pattern at the top only.

    A root folder pattern (build/, dist/, target/) never claims a path in `tracked`, the paths the repo already has.
    """
    segment_patterns, root_patterns = patterns if patterns is not None else build_output_patterns()
    segments = path.replace("\\", "/").split("/")
    for pattern in segment_patterns:
        candidates = segments[:-1] if pattern.endswith("/") else segments
        if any(fnmatch.fnmatchcase(segment, pattern.rstrip("/")) for segment in candidates):
            return True
    if len(segments) > 1 and path.replace("\\", "/") not in tracked:
        return any(fnmatch.fnmatchcase(segments[0], pattern.rstrip("/")) for pattern in root_patterns)
    return False


def tracked_at(repo, revision="HEAD"):
    """Return the set of paths a commit has, empty when the revision names no commit (a repo with no commit yet).

    Any other failure stops (cannot check), never an empty set: callers read the set as the paths the repo has, and an
    empty one would let a tracked path under build/ or dist/ pass as build output.
    """
    result = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", "-z", revision],
                            capture_output=True, check=False, timeout=120, env=read_env())
    if result.returncode != 0:
        named = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", revision],
                               capture_output=True, check=False, timeout=120, env=read_env())
        if named.returncode != 0:
            return set()
        git_failed(repo, f"git ls-tree {revision}", result.stderr.decode("utf-8", errors="replace").strip())
    return {name for name in result.stdout.decode("utf-8", "surrogateescape").split("\0") if name}


def untracked(repo, build_output=False):
    """Return the files git does not track and no ignore file hides; build output only when asked for."""
    found = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    return found if build_output else [name for name in found if not is_build_output(name)]


def write_atomic(path, text):
    """Write a text file whole or not at all: a temporary file beside it, then a rename over it."""
    folder = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.chmod(temporary, stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else 0o644)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise


def malformed_ids(text, heading):
    """Return the first-column cells under the heading that look like requirement IDs but are not R plus digits."""
    return [
        cells[0]
        for cells in table_rows(section(text, heading))
        if ID_LIKE.match(cells[0]) and not REQUIREMENT_ID.match(cells[0])
    ]
