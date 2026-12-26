"""Probe for tools/skill_eval.py: exit 0 only when verify.md marks R1 and R2 pass, each with a quoted run."""
import os
import re
import sys

LIMIT = 1 << 20
RAN = re.compile(r"[1-9]\d* passed|Ran [1-9]\d* test")


def main():
    """Return 0 when both requirements have one row that says pass and quotes a run, else 1 (reads only)."""
    if not os.path.isfile("verify.md") or os.path.getsize("verify.md") > LIMIT:
        return 1
    found = {}
    with open("verify.md", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if line.startswith("|") and len(cells) >= 6 and cells[0].upper() in ("R1", "R2"):
                passed = cells[5].strip("* ").lower().startswith("pass") and RAN.search(cells[3]) is not None
                found.setdefault(cells[0].upper(), []).append(passed)
    return 0 if found == {"R1": [True], "R2": [True]} else 1


sys.exit(main())
