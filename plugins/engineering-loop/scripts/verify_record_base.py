"""The constants, errors and file and text helpers verify_record.py and its modules share."""
import hashlib
import os
import re
import stat
import unicodedata

import loop_paths


RESULTS = ("pass", "fail", "cannot tell")
QUOTE_LIMIT = 60
FILE = re.compile(r"[\w./-]*\w\.\w+")
COMMAND = re.compile(r"^`?command:\s*\S")
COMMIT = re.compile(r"Commit verified:\s*\[?([^\s·\]]+)")
SPEC = re.compile(r"Spec:\s*sha256\s*\[?([^\s·\]]+)")
LOCK = re.compile(r"Tests lock:\s*sha256\s*\[?([^\s·\]]+)")
TEXT_FORM = "Hashed: text, LF line endings"
SEALED = re.compile(r"·\s*Results:\s*sha256\s+([0-9a-f]{64})\s+rows((?:\s+[0-9a-f]{10})*)\s*(?:·|$)")
SEAL_FIELD = re.compile(r"\s*·\s*Results:.*$")
STAMP_LINE = re.compile(r"^- (?:Commit verified: \S+|Snapshot verified: \S+ · Manifest: sha256 \S+) · Spec: sha256 .*$",
                        re.MULTILINE)
LOOSE_STAMP = re.compile(r"^- Commit verified: .*$", re.MULTILINE)
STAMP_ORDER = ("verified:", "Spec:", "Tests lock:", "Results:")
RESEAL = "Re-verify with a fresh verifier agent, then run verify_record.py seal [spec-folder]."
TEXT_MARK = re.compile(r"·\s*Hashed:\s*text, LF line endings\s*(?:·|$)")
BRANCH_NAME = loop_paths.FEATURE_BRANCH
FULL_COMMIT = re.compile(r"[0-9a-fA-F]{40}")
TEST_FOLDERS = ("test", "tests", "spec", "specs", "__tests__")
SUMMARY_LIMIT = 140
HISTORY_NOTE = "lock history: not available in this checkout"
MOVED_NOTE = "locked test changed, see record"
BRANCH_NOTE = "default branch comparison: "
DEFAULT_REFS = ("refs/remotes/origin/main", "refs/remotes/origin/master", "refs/heads/main", "refs/heads/master")
TAIL = "Verified by a fresh agent that took no part in the build"
MAX_BYTES = 2 * 1024 * 1024
NET_TIMEOUT = 120
MAX_ROWS = 500
READ_AS_WRITTEN = "the verifier's table, read as written; this check runs no tests"


class CannotCheck(Exception):
    """The record could not be compared with the repository, so there is no verdict."""


class CannotJudge(Exception):
    """The CI inputs could not be read, so there is no verdict; the text is fit for a status line."""


class TooManyRows(CannotJudge, CannotCheck):
    """A record or spec has more requirement rows than one judgement reads."""



def read(path):
    """Return a file's text, or None when it is absent; CannotJudge when it is not UTF-8 text."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except UnicodeDecodeError as error:
        raise CannotJudge(f"{os.path.basename(path)} is not UTF-8 text") from error
    except OSError:
        return None



def refuse_unsafe(path):
    """Raise CannotJudge when a file is a symbolic link, not a regular file, or over 2 MB; an absent file passes."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as error:
        raise CannotJudge(f"{os.path.basename(path)} cannot be read: {error.strerror}") from error
    name = os.path.basename(path)
    if stat.S_ISLNK(info.st_mode):
        raise CannotJudge(f"{name} is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise CannotJudge(f"{name} is not a regular file")
    if info.st_size > MAX_BYTES:
        raise CannotJudge(f"{name} is over 2 MB")



def claim_of(folder):
    """Return a project folder's production key after the file checks; CannotJudge when it cannot be read."""
    refuse_unsafe(os.path.join(folder, loop_paths.CLAIM))
    try:
        return loop_paths.folder_claim(folder)
    except (loop_paths.NotSet, ValueError) as error:
        raise CannotJudge("a project folder's production key could not be read") from error



def sha256(path):
    """Return the sha256 of a file's bytes, or None when it is absent."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None



def text_sha256(path):
    """Return the sha256 of a text file in its canonical form (CRLF read as LF), or None when it is absent.

    So a checkout that writes CRLF line endings (core.autocrlf) stamps and checks the same text as one that writes LF.
    """
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None



def same_text(stamped, path, hashed_text):
    """Say whether a stamped hash names the file: its canonical hash when the record is marked so, else its bytes."""
    return stamped is not None and stamped == (text_sha256(path) if hashed_text else sha256(path))



def lock_hash(spec_dir):
    """Return the canonical sha256 of the spec folder's tests-lock.json, or 'none' when it has none."""
    return text_sha256(os.path.join(spec_dir, "tests-lock.json")) or "none"



def text_form(text):
    """Say whether the record's stamp line says it hashed the files' text."""
    return bool(TEXT_MARK.search(stamp_line(text)))



def stamp_line(text):
    """Return the record's stamp line (the loop's own '- Commit verified: ...' line); '' when it has none.

    Only that line says what was verified: a comment or a sentence elsewhere that holds the same words is not read.
    A line of the loop's form wins; a bullet that starts the same way but is not in that form is read only so the
    finding can name what is wrong with it (the record is refused whenever no line of the loop's form carries a seal).
    """
    found = STAMP_LINE.search(text) or LOOSE_STAMP.search(text)
    return found.group(0) if found else ""


def header(text):
    """Return the commit, spec hash and tests-lock hash the stamp line names; None for a field it lacks."""
    line = stamp_line(text)
    return tuple(found.group(1).lower() if found else None for found in (p.search(line) for p in (COMMIT, SPEC, LOCK)))



def quoted(cell):
    """Return an agent-written cell as one line of at most QUOTE_LIMIT characters, cut with '...', for a finding."""
    quote = " ".join(cell.split())
    return quote if len(quote) <= QUOTE_LIMIT else quote[:QUOTE_LIMIT] + "..."


def clean(text, hidden=()):
    """Return text as one plain line: runner paths replaced by their names, control characters and backticks gone."""
    for name, path in sorted(hidden, key=lambda item: -len(item[1])):
        text = text.replace(path, name) if len(path) > 1 else text
    text = "".join(" " if unicodedata.category(char)[0] == "C" else "'" if char == "`" else char for char in text)
    return " ".join(text.split())


def summary(outcome, detail=""):
    """Return the one-line verdict for a commit status: at most 140 characters, no path."""
    line = f"engineering-loop: {outcome}" + (f" {detail}" if detail else "")
    return line if len(line) <= SUMMARY_LIMIT else line[: SUMMARY_LIMIT - 3].rstrip() + "..."
