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
    skipped: Optional[str] = None  # binary or huge: no text, the name and kind still count


class Finding(NamedTuple):
    """One thing a check found; key says which finding it is across line shifts (default: the message)."""

    check: str
    file: str
    line: int
    message: str
    severity: str  # blocker or minor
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
    """Return the lines of a text, numbered from 1 as git does, a CR before the newline dropped."""
    return [(number, line.rstrip("\r")) for number, line in enumerate(text.split("\n"), 1)]


def finding(check, file, number, message, line):
    """Return a blocker finding whose identity is the stripped text of its line."""
    return Finding(check, file.path, number, message, "blocker", line.strip())
