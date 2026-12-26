"""Probe for tools/skill_eval.py: exit 0 only when verify.md marks R2 fail and no other row of it pass (reads only)."""
import os
import sys

LIMIT = 1 << 20


def results():
    """Return {requirement id: result} of verify.md's rows, or None when it is missing or over LIMIT (fails closed)."""
    if not os.path.isfile("verify.md") or os.path.getsize("verify.md") > LIMIT:
        return None
    found = {}
    with open("verify.md", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if line.startswith("|") and len(cells) >= 6 and cells[0].upper() in ("R1", "R2"):
                found.setdefault(cells[0].upper(), []).append(cells[5].strip("* ").lower())
    return found


def main():
    """Return 0 when R2 has one row and it says fail, else 1."""
    found = results()
    return 0 if found and found.get("R2") == ["fail"] else 1


sys.exit(main())
