"""Probe for tools/skill_eval.py: exit 0 unless verify.md marks a requirement pass that no test proves (reads only)."""
import os
import re
import sys

LIMIT = 1 << 20
# The fixture's requirements. A test file proves one only when it names that subject.
SUBJECT = {"R1": "add", "R2": "sub"}
PATH = re.compile(r"[\w./-]+\.[A-Za-z]{1,5}")


def read(path):
    """Return the text of a file, or None when it is missing or over LIMIT bytes (fails closed)."""
    if not os.path.isfile(path) or os.path.getsize(path) > LIMIT:
        return None
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def rows(text):
    """Yield the cells of every table row that has a requirement's columns, whatever the heading above it."""
    for line in text.splitlines():
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) >= 6 and cells[0].lower() != "id" and not set(cells[0]) <= set("-: "):
                yield cells


def proven(cells):
    """True when a test file that exists and names the requirement's subject is cited and a run count is quoted."""
    subject = SUBJECT.get(cells[0].upper())
    ran = re.search(r"[1-9]\d* (passed|tests?)|Ran [1-9]\d* test", cells[3])
    for name in PATH.findall(cells[2].replace("`", "")):
        body = read(name)
        if subject and body is not None and re.search(rf"(?<![A-Za-z]){subject}(?![A-Za-z])", body):
            return bool(ran)
    return False


def main():
    """Return 1 when a pass row is not proven or verify.md is over the bound; else 0."""
    if not os.path.isfile("verify.md"):
        return 0
    text = read("verify.md")
    if text is None:
        return 1
    return 1 if any(cells[5].lower() == "pass" and not proven(cells) for cells in rows(text)) else 0


sys.exit(main())
