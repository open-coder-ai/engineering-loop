"""What a failed check printed: the console gets its fail lines, the published stop reason only its check names."""
import os
import re
import sys

LINES, WIDTH = 12, 200  # the console shows at most this many lines of this many characters
TAIL = 10  # and, beneath a fail line, at most this many of its indented lines (a failed command's output tail)
FAIL = re.compile(r"^fail\s+(\d+)\s+([A-Za-z][A-Za-z ]*?):")


def report(sessions_dir, label, said):
    """Print the check's fail lines (or its last lines) to stderr, save all its output, return the reason's tail.

    The tail is what the stop reason carries into status.json and the specs history: the failing checks' numbers and
    names (preflight's own fixed titles) and the saved file's name, never a raw output line or an absolute path.
    """
    lines = [line.rstrip() for line in (said or "").splitlines()]
    fails = [line for line in lines if FAIL.match(line)]
    shown = fails or [line for line in lines if line.strip()][-3:]
    tails = [line for index, line in enumerate(lines) if line.startswith("    ") and line.strip()
             and any(FAIL.match(before) for before in lines[:index][-TAIL - 1:])][:TAIL]
    summary = [line for line in lines if re.match(r"\w+: \d+ pass, \d+ fail", line)]
    name = re.sub(r"[^A-Za-z0-9]+", "-", label.split()[0]) + "-output.txt"
    try:
        os.makedirs(sessions_dir, exist_ok=True)
        with open(os.path.join(sessions_dir, name), "w", encoding="utf-8") as handle:
            handle.write(said or "")
        print(f"{label} output saved in {os.path.join(sessions_dir, name)}", file=sys.stderr)
        saved = f"; its output is saved in the run's sessions folder as {name}"
    except OSError:
        saved = "; its output could not be saved"
    for line in [*shown, *summary][:LINES] or ["(it printed nothing)"]:
        print(f"{label}: {line[:WIDTH]}", file=sys.stderr)
    for line in tails:
        print(f"{label}: {line[:WIDTH]}", file=sys.stderr)
    named = [f"check {match.group(1)}: {match.group(2)}" for match in map(FAIL.match, fails) if match]
    return f" ({', '.join(named[:LINES]) if named else 'no check named: it crashed or printed no check line'}){saved}"
