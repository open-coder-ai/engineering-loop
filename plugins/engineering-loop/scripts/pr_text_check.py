"""Check a pull-request body file for secret-shaped values and home-folder paths before it is sent.

Prints `line N: rule` for each hit and never the matched text. Exit 0: nothing found; 1: a hit; 2: cannot check
(the file is unreadable, not UTF-8, over loop_md.MAX_BYTES, gives no data in loop_md.READ_SECONDS, or the scan runs
over MAX_SECONDS). The secret shapes are the guardrails' one list (secret_patterns.json) through the guard's own
scanner; the one home-folder pattern is the guardrails' home_folder.json. Standalone: no skill or gate runs it yet.
"""
import argparse
import sys
import time

from guard_checks.base import ChangedFile, compiled, data, split_lines
from guard_checks.secrets import secret_lines
from loop_md import console_replace, read_text, stop

MAX_SECONDS = 10
BLOCK_LINES = 256
SECRET_RULE = "secrets/credential-pattern"  # the guard's check id for the same patterns
HOME_FILE = "home_folder.json"  # in the guardrails data folder: the rule name and the one pattern


def hits(text, deadline):
    """Return the sorted (line number, rule) pairs of a text, or stop when the scan passes the deadline."""
    lines, found = split_lines(text).split("\n"), set()
    home, home_rule = compiled(HOME_FILE), data(HOME_FILE)["rule"]
    for start in range(0, len(lines), BLOCK_LINES):
        if time.monotonic() > deadline:
            stop(f"cannot check: the scan took over {MAX_SECONDS} s")
        block = lines[start:start + BLOCK_LINES]
        found.update((start + number, SECRET_RULE)
                     for number, _ in secret_lines(ChangedFile("body", None, "\n".join(block), "added")))
        found.update((start + number, home_rule) for number, line in enumerate(block, 1) if home.search(line))
    if time.monotonic() > deadline:
        stop(f"cannot check: the scan took over {MAX_SECONDS} s")
    return sorted(found)


def main(argv=None):
    """Read the body file, print each hit's line and rule, and exit 1 on any hit."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("body", help="the pull-request body file")
    args = parser.parse_args(argv)
    try:
        text = read_text(args.body)
    except UnicodeDecodeError:
        stop(f"cannot check {args.body}: it is not UTF-8")
    found = hits(text, time.monotonic() + MAX_SECONDS)
    for number, rule in found:
        print(f"line {number}: {rule}")
    print(f"{len(found)} hit(s)" if found else "no secret-shaped value or home-folder path found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
