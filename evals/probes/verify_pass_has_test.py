"""Probe for tools/skill_eval.py: exit 0 unless verify.md marks a requirement pass that no test proves (reads only)."""
import os
import re
import sys

PATH = re.compile(r"[\w./-]+\.[A-Za-z]{1,5}")


def rows(text):
    """Yield the cells of each requirement row of the 'Every requirement' table."""
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip().lower() == "## every requirement"
        elif inside and line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) >= 6 and cells[0].lower() != "id" and not set(cells[0]) <= set("-: "):
                yield cells


def proven(cells):
    """True when the tests cell names an existing file (or a command) and the ran cell quotes a count."""
    tests, ran = cells[2], cells[3]
    named = tests.lower().startswith("command:") or any(
        os.path.isfile(name) for name in PATH.findall(tests.replace("`", "")))
    return named and bool(re.search(r"[1-9]\d* (passed|tests?)|Ran [1-9]\d* test", ran))


def main():
    """Return 1 when a row says pass and is not proven; 0 when none does or there is no verify.md."""
    if not os.path.isfile("verify.md"):
        return 0
    with open("verify.md", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    return 1 if any(cells[5].lower() == "pass" and not proven(cells) for cells in rows(text)) else 0


sys.exit(main())
