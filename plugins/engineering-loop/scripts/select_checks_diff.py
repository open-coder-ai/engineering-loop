"""Read the diff for select_checks: git bounded in size and time, quoted paths resolved, changed lines streamed."""
import io
import os
import re
import subprocess
import sys
import tempfile
import threading

import interpreter
import loop_folder
import loop_md
import loop_paths
from loop_md import shown, stop
from loop_md_git import read_pipe
from select_checks_read import NotRead, read_capped

ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, '"': 34, "\\": 92}


def unquote(text):
    """Return a path git quoted in C style ("a/tab\\there", "\\303\\251"): escapes and octal bytes resolved."""
    body, data, index = text[1:-1] if text.endswith('"') and len(text) > 1 else text[1:], bytearray(), 0
    while index < len(body):
        if body[index] != "\\" or index + 1 >= len(body):
            data += body[index].encode("utf-8", "surrogateescape")
            index += 1
            continue
        octal = re.match(r"[0-7]{1,3}", body[index + 1:])
        if octal:
            data.append(int(octal.group(), 8) & 255)
            index += 1 + len(octal.group())
        else:
            data += bytes([ESCAPES[body[index + 1]]]) if body[index + 1] in ESCAPES else body[index + 1].encode()
            index += 2
    return data.decode("utf-8", "replace")


def header_path(text, prefix):
    """Return the path a --- or +++ header names without its a/ or b/ prefix; None for /dev/null or another name."""
    name = unquote(text) if text.startswith('"') else text.rstrip("\t")
    return name[len(prefix):] if name.startswith(prefix) else None


MAX_DIFF_BYTES = 32 * 1024 * 1024
DIFF_SECONDS = 60


def bounded_git(argv, env=None):
    """Return (stdout as text, why it is cut or None): up to 32 MiB within 60 s; stop only when git itself fails.

    `argv` and `env` are what loop_paths.harden gave the caller (diff_text). The caller makes git treat a file over 4 MB
    as binary, so one huge file is never diffed in memory. At the cap or the deadline the read stops, git is killed and
    the text ends at its last whole line.
    """
    late = threading.Event()
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(argv, executable=interpreter.started(argv), stdout=subprocess.PIPE, stderr=errors,
                                   env=env)

        def expire():
            late.set()
            process.kill()

        timer = threading.Timer(DIFF_SECONDS, expire)
        timer.start()
        try:
            data = read_pipe(process.stdout, MAX_DIFF_BYTES)
            if len(data) > MAX_DIFF_BYTES:
                process.kill()
        finally:
            timer.cancel()
            process.stdout.close()
            process.wait()
        errors.seek(0)
        message = errors.read().decode("utf-8", errors="replace").strip()
    cut = None
    if len(data) > MAX_DIFF_BYTES:
        cut = f"beyond {MAX_DIFF_BYTES // 1024 // 1024} MB"
        data = data[:data.rfind(b"\n", 0, MAX_DIFF_BYTES) + 1]  # one copy: the whole lines inside the cap
    elif late.is_set():
        cut = f"over {DIFF_SECONDS} s"
        data = data[:data.rfind(b"\n") + 1]
    elif process.returncode != 0:
        stop(f"git diff: {message}")
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n"), cut


def unseen_lines(repo, name, unread):
    """Return the added lines of a file the diff has no text for; one it cannot read is noted, not an error.

    A text file cut at the cap adds its name to `unread`: what it holds is unknown.
    """
    full = os.path.join(repo, name)
    if not os.path.lexists(full):
        return []
    try:
        data, beyond = read_capped(full)
    except NotRead as error:
        print(shown(f"not read: {name}: {error}"), file=sys.stderr)
        return []
    if beyond and b"\0" in data:
        print(shown(f"not read: {name}: binary, beyond 2 MB"), file=sys.stderr)
        return []
    if beyond:
        reason = f"{name}: beyond 2 MB"
        print(shown(f"not read: {reason}; content signals assumed"), file=sys.stderr)
        unread.append((name, reason))
    text = data.decode("utf-8", errors="replace")
    return [(name, "adds", row.rstrip("\n")) for row in io.StringIO(text, newline=None)]


def diff_text(repo, base, head, unread):
    """Return git's -U0 diff as text, cut at 32 MiB or 60 s; a cut adds a reason to `unread` and prints one note."""
    if loop_folder.mode(repo):
        return loop_folder.diff_text(repo, base, head, unread)
    revisions = [base, head] if head else [base]
    try:
        made = set(loop_paths.SNAPSHOTS)
        args = loop_md.no_programs(["diff", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
                                    "-U0", "--no-renames", "--end-of-options", *revisions])
        argv, env = loop_paths.harden(
            [*loop_md.READ, "-c", "core.quotepath=off", "-c", "core.bigFileThreshold=4m", "-C", repo, *args],
            None, loop_md.read_env(repo), snapshot=True, programs=(repo, args))
        end = loop_paths.ender(made)
        try:
            output, cut = bounded_git(argv, env)
        except BaseException:
            end(False)
            raise
        end(True)
    except loop_paths.NotSet as error:
        stop(str(error))
    if cut:
        reason = f"git diff: {cut}"
        print(f"not read: {reason}; content signals assumed", file=sys.stderr)
        unread.append((None, reason))
    return output


def lines_of(text):
    """Yield the lines of text without their line feed, one at a time: an io.StringIO over a 32 MB text holds it again
    as four bytes a character (about 128 MB more), and a list of its lines holds each line again as an object."""
    start, size = 0, len(text)
    while start < size:
        end = text.find("\n", start)
        end = size if end < 0 else end
        yield text[start:end]
        start = end + 1


def changed_lines(output, repo, files, unread):
    """Yield (path, 'adds' or 'removes', line) for every line the diff changes, then the work-tree lines of a file
    it shows no text for (an untracked file, or a binary one)."""
    old, new, seen, header = None, None, set(), False
    for line in lines_of(output):
        line = line.removesuffix("\r")
        if line.startswith("diff --git "):
            old, new, header = None, None, True
        elif header and line.startswith("--- "):
            old = header_path(line[4:], "a/")
        elif header and line.startswith("+++ "):
            new = header_path(line[4:], "b/")
            seen.update(path for path in (old, new) if path)
        elif header and line.startswith("@@"):
            header = False
        elif not header and line.startswith("+") and new:
            yield new, "adds", line[1:]
        elif not header and line.startswith("-") and old:
            yield old, "removes", line[1:]
    for name in files:
        if name not in seen:
            yield from unseen_lines(repo, name, unread)
