"""List the commit subjects in a range that are not Conventional Commits headers; a report that refuses nothing.

It exits 0 in every case: a subject it lists, an unreadable repository, a bad range, an over-cap log or a report it
cannot write. Nothing in the loop reads its output; it is advice for a person.
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unicodedata

import loop_md
import loop_paths
from loop_md import console_replace

TYPES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commit_subjects_types.json")
REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./@^~+-]*")
TYPE = re.compile(r"[a-z]+")
HELD_BYTES = 4096  # of each record (sha, tab, subject) kept while reading; the rest is only counted
SHOWN_CHARS = 200  # of each subject printed, after escaping; the rest is a `...(+N bytes)` mark
ERROR_BYTES = 4096  # of git's stderr read for a message
ESCAPED = ("Cc", "Cf", "Cs", "Zl", "Zp")


class Parser(argparse.ArgumentParser):
    """An argument parser whose usage error is a `cannot check` line and exit 0, like every other outcome."""

    def error(self, message):
        """Print the usage error as `cannot check` and exit 0."""
        report([f"cannot check: {shown(message)[0]}"])
        sys.exit(0)


def shown(text, limit=None):
    """Return (text with backslash, control, format, separator and undecodable characters escaped, characters used).

    With a limit, stop before the escaped text would pass it.
    """
    pieces, size, used = [], 0, 0
    for char in text:
        code = ord(char)
        if char == "\\":
            piece = "\\\\"
        elif 0xDC80 <= code <= 0xDCFF:
            piece = f"\\x{code - 0xDC00:02x}"
        elif char == "\n" or unicodedata.category(char) in ESCAPED:
            piece = f"\\u{code:04x}"
        else:
            piece = char
        if limit is not None and size + len(piece) > limit:
            break
        pieces.append(piece)
        size += len(piece)
        used += 1
    return "".join(pieces), used


def one_line(message):
    """Return a message as one escaped line."""
    return shown(" ".join(str(message).split()))[0]


def report(lines):
    """Write the lines to stdout unbuffered; a closed reader or a write error ends the run with exit 0."""
    data = "".join(line + "\n" for line in lines)
    if sys.stdout is None:
        return
    try:
        descriptor = sys.stdout.fileno()
    except (AttributeError, OSError, ValueError):
        descriptor = None
    try:
        if descriptor is None:
            sys.stdout.write(data)
            return
        encoded = data.encode(getattr(sys.stdout, "encoding", None) or "utf-8", errors="replace")
        while encoded:
            encoded = encoded[os.write(descriptor, encoded):]
    except BrokenPipeError:
        raise SystemExit(0) from None
    except OSError as error:
        try:
            sys.stderr.write(f"cannot check: cannot write the report: {error.strerror or error}\n")
            sys.stderr.flush()
        except (AttributeError, OSError, ValueError):
            pass
        raise SystemExit(0) from None


def header(types):
    """Return the Conventional Commits header pattern for the listed types; a type matches in any letter case."""
    return re.compile(r"^(?ai:" + "|".join(map(re.escape, types)) + r")(\([^()\r\n]+\))?!?: \S")


def load_types(path):
    """Return the type list from the data file, or raise ValueError naming what is wrong with it."""
    text, message = read_types_text(path)
    if message:
        raise ValueError(message)
    try:
        types = json.loads(text).get("types")
    except (ValueError, AttributeError, RecursionError):
        raise ValueError(f"{path} is not a JSON object") from None
    if not isinstance(types, list) or not types or not all(isinstance(t, str) and TYPE.fullmatch(t) for t in types):
        raise ValueError(f"{path} has no list of lowercase type words under \"types\"")
    return types


def read_types_text(path):
    """Return (text, None) of the types file through loop_md.read_text, or (None, message) when it stops."""
    captured = io.StringIO()
    stderr, sys.stderr = sys.stderr, captured
    try:
        return loop_md.read_text(path), None
    except SystemExit:
        return None, captured.getvalue().strip().removeprefix("error: ") or "the read stopped"
    except (OSError, UnicodeDecodeError) as error:
        return None, f"cannot read {path}: {error}"
    finally:
        sys.stderr = stderr


def parse_range(text):
    """Return (base, head) for a plain `base..head`, or raise ValueError."""
    parts = text.split("..")
    if len(parts) != 2 or not all(REF.fullmatch(part) for part in parts):
        raise ValueError(f"{text!r} is not a plain <base>..<head> range")
    return parts


def scan(repo, argv, each):
    """Run git; call each(held bytes, record size) per NUL-ended record; raise ValueError when git cannot list them.

    The whole output has loop_md's cap and deadline. Of each record only HELD_BYTES are kept; the rest is counted.
    """
    if not repo:
        raise ValueError("the repository argument is empty")
    command = f"git {' '.join(argv)}"
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"  # a partial clone's promisor remote would run its own upload-pack command
    argv = loop_md.no_programs(argv)
    late, over = threading.Event(), False
    made = set(loop_paths.SNAPSHOTS)
    captured = io.StringIO()
    stderr, sys.stderr = sys.stderr, captured  # loop_md's stop() prints its refusal; this script reports it as a line
    try:
        launch, env = loop_paths.harden([*loop_md.READ, "-C", repo, *argv], None, env, snapshot=True,
                                        programs=(repo, argv))
    except loop_paths.NotSet as error:
        raise ValueError(f"{command}: {error}") from None
    except SystemExit:
        said = captured.getvalue().strip().removeprefix("error: ")
        raise ValueError(said or f"{command}: the read stopped") from None
    finally:
        sys.stderr = stderr
    finish = loop_paths.ender(made)
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(launch, stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL, env=env)
        except OSError as error:
            finish(False)
            raise ValueError(f"{command}: {error.strerror or error}") from None

        def expire():
            late.set()
            process.kill()

        timer = threading.Timer(loop_md.GIT_SECONDS, expire)
        timer.start()
        total, held, size = 0, bytearray(), 0
        try:
            while not over:
                chunk = process.stdout.read1(1 << 16)
                if not chunk:
                    break
                total += len(chunk)
                over = total > loop_md.MAX_GIT_BYTES
                start = 0
                while not over:
                    end = chunk.find(b"\0", start)
                    piece = chunk[start:] if end < 0 else chunk[start:end]
                    held += piece[:max(0, HELD_BYTES - len(held))]
                    size += len(piece)
                    if end < 0:
                        break
                    each(bytes(held), size)
                    held.clear()
                    size, start = 0, end + 1
        except BaseException:
            finish(False)
            raise
        finally:
            if over or process.poll() is None and sys.exc_info()[0] is not None:
                process.kill()
            timer.cancel()
            process.stdout.close()
            process.wait()
        errors.seek(0)
        message = errors.read(ERROR_BYTES).decode("utf-8", errors="replace").strip()
    finish(not over and not late.is_set() and process.returncode == 0)
    if over:
        raise ValueError(f"{command}: its output is over {loop_md.MAX_GIT_BYTES // 1024 // 1024} MB")
    if late.is_set():
        raise ValueError(f"{command}: it took over {loop_md.GIT_SECONDS} s")
    if process.returncode != 0:
        raise ValueError(f"{command}: {message}")


def whole_characters(data):
    """Return the bytes without a UTF-8 character cut off at their end."""
    end = len(data)
    start = end
    while start > 0 and end - start < 3 and data[start - 1] & 0xC0 == 0x80:
        start -= 1
    if start > 0 and data[start - 1] >= 0xC0:
        lead = data[start - 1]
        need = 2 if lead < 0xE0 else 3 if lead < 0xF0 else 4
        if end - (start - 1) < need:
            return data[:start - 1]
    return data


def run(repo, span):
    """Print each non-conforming subject in the range as it is read, then a count or `cannot check` line."""
    try:
        base, head = parse_range(span)
        pattern = header(load_types(TYPES_FILE))
    except ValueError as error:
        report([f"cannot check: {one_line(error)}"])
        return
    counts, batch = [0, 0], []

    def each(held, size):
        """Classify one record and queue its line when it is listed; a record over HELD_BYTES is not classified."""
        whole = size <= len(held)
        sha, _, subject = (held if whole else whole_characters(held)).decode(
            "utf-8", errors="surrogateescape").partition("\t")
        counts[0] += 1
        if whole and pattern.match(subject):
            return
        counts[1] += 1
        text, used = shown(subject, SHOWN_CHARS)
        rest = size - len(sha.encode("utf-8", errors="surrogateescape")) - 1
        rest -= len(subject[:used].encode("utf-8", errors="surrogateescape"))
        line = f"{shown(sha)[0][:12]} {text}" + (f"...(+{rest} bytes)" if rest > 0 else "")
        batch.append(line if whole else f"{line} [too long to classify: over {HELD_BYTES} bytes]")
        if len(batch) >= 256:
            report(batch)
            batch.clear()

    argv = ["log", "--no-show-signature", "--encoding=UTF-8", "-z", "--format=%H%x09%s", "--end-of-options",
            f"{base}..{head}", "--"]
    try:
        scan(repo, argv, each)
    except ValueError as error:
        report(batch + [f"cannot check: {one_line(error)}"])
        return
    report(batch + [f"{counts[1]} of {counts[0]} subjects in {base}..{head} are not Conventional Commits headers"])


def main(argv=None):
    """Report the range's non-conforming subjects; return 0."""
    console_replace()
    parser = Parser(description=__doc__.splitlines()[0], allow_abbrev=False)
    parser.add_argument("repo", help="the git repository to read")
    parser.add_argument("--range", required=True, dest="span", metavar="BASE..HEAD", help="the commits to read")
    args = parser.parse_args(argv)
    run(args.repo, args.span)
    return 0


if __name__ == "__main__":
    sys.exit(main())
