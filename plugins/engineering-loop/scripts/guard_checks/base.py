"""The check interface: the change and finding rows, the data folder and the helpers every check uses."""
import json
import os
import re
from typing import NamedTuple, Optional

from loop_md import stop

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARDRAILS = os.path.join(os.path.dirname(SCRIPTS), "guardrails")
DATA = os.path.join(GUARDRAILS, "data")
_CACHE = {}


class ChangedFile(NamedTuple):
    """One file of the change: its path, text before and after (None when absent), and how it changed."""

    path: str
    old: Optional[str]
    new: Optional[str]
    kind: str = "modified"  # added, modified, deleted, renamed, or unchanged (the baseline view)
    old_path: Optional[str] = None
    skipped: Optional[str] = None  # too-large, unreadable or submodule: no text, the name and kind still count


class Finding(NamedTuple):
    """One thing a check found; key says which finding it is across line shifts (default: the message)."""

    check: str
    file: str
    line: int
    message: str
    severity: str  # blocker (SARIF error), warning, or minor (note)
    key: str = ""


def data(name):
    """Return a JSON file of the guardrails data folder."""
    path = os.path.join(DATA, name)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        stop(f"{path} cannot be read: {error}")


def compiled(name):
    """Return a data file's regular expression (one pattern, or pattern_lines joined), compiled once per process."""
    if name not in _CACHE:
        found = data(name)
        try:
            text = "\n".join(found["pattern_lines"]) if "pattern_lines" in found else found["pattern"]
            _CACHE[name] = re.compile(text)
        except re.error as error:
            stop(f"{name}: {error}")
    return _CACHE[name]


def lines_of(text):
    """Return the lines of a text, numbered from 1, CRLF and CR-only endings read as newlines."""
    return list(enumerate(split_lines(text).split("\n"), 1))


def finding(check, file, number, message, line, severity="blocker"):
    """Return a finding whose identity is the stripped text of its line."""
    return Finding(check, file.path, number, message, severity, line.strip())


def glob_regex(pattern):
    """Return the regular expression of a path glob: ** crosses folders, * and ? stay inside one, **/ may be empty."""
    out, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif pattern.startswith("**", index):
            out, index = out + ".*", index + 2
        else:
            char = pattern[index]
            out, index = out + ("[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char)), index + 1
    return re.compile(out + r"\Z")


def is_test_path(path):
    """Say whether a path matches a test_path_globs glob of fixtures.json."""
    return any(glob_regex(item).match(path) for item in data("fixtures.json")["test_path_globs"])


def split_lines(text):
    """Return a text with CRLF and lone CR read as newlines, so a CR-only file has lines too."""
    return text.replace("\r\n", "\n").replace("\r", "\n")
