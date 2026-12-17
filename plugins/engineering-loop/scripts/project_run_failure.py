"""What a failed check printed, for the stop message: its fail lines or last lines, and a file of it all."""
import os
import re


def detail(sessions_dir, label, said):
    """Return the failing lines of a check's output and where all of it was saved, as text to follow a message."""
    lines = [line.rstrip() for line in (said or "").splitlines()]
    shown = [line for line in lines if line.startswith("fail") or re.match(r"\w+: \d+ pass, \d+ fail", line)]
    if not shown:  # a crash prints no fail line: its last lines (a traceback's end) say what happened
        shown = [line for line in lines if line.strip()][-3:]
    try:
        os.makedirs(sessions_dir, exist_ok=True)
        path = os.path.join(sessions_dir, re.sub(r"[^A-Za-z0-9]+", "-", label.split()[0]) + "-output.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(said or "")
        where = f"; the whole output is in {path}"
    except OSError:
        where = "; its output could not be saved"
    return f" ({'; '.join(shown[:12]) if shown else 'it printed nothing'}{where})"
