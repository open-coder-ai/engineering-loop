"""Check a pull-request body file for secret-shaped values and home-folder paths before it is sent.

Prints `line N: rule` for each hit and never the matched text. Exit 0: nothing found; 1: a hit; 2: cannot check
(the file is unreadable, not UTF-8, over loop_md.MAX_BYTES, gives no data in loop_md.READ_SECONDS, or the scan runs
over MAX_SECONDS). The secret shapes are the guardrails' one list (secret_patterns.json) through the guard's own
scanner; the home-folder pattern below is the only pattern of this script. Standalone: no skill or gate runs it yet.
"""
import argparse
import re
import sys
import time

from guard_checks.base import ChangedFile, split_lines
from guard_checks.secrets import secret_lines
from loop_md import console_replace, read_text, stop

MAX_SECONDS = 10
BLOCK_LINES = 256
SECRET_RULE = "secrets/credential-pattern"  # the guard's check id for the same patterns
HOME_FOLDER = {
    "rule": "local/home-folder-path",
    # a home folder with a user name: /home/NAME, /Users/NAME, C:\Users\NAME, /c/Users/NAME, and /root/ with a name
    # after it; not after a word character or another path segment, so /usr/home/x or https://host/home/x do not
    # count; a placeholder such as <you>, $USER or ... is not a name
    "pattern": r"(?<![\w.~/\\-])(?:(?:/home|/Users|[A-Za-z]:[\\/]{1,2}[Uu]sers|/[A-Za-z]/[Uu]sers)[\\/]{1,2}"
               r"[A-Za-z0-9_][A-Za-z0-9._-]*|/root/[A-Za-z0-9._-])",
}
HOME = re.compile(HOME_FOLDER["pattern"])


def hits(text, deadline):
    """Return the sorted (line number, rule) pairs of a text, or stop when the scan passes the deadline."""
    lines, found = split_lines(text).split("\n"), set()
    for start in range(0, len(lines), BLOCK_LINES):
        if time.monotonic() > deadline:
            stop(f"cannot check: the scan took over {MAX_SECONDS} s")
        block = lines[start:start + BLOCK_LINES]
        found.update((start + number, SECRET_RULE)
                     for number, _ in secret_lines(ChangedFile("body", None, "\n".join(block), "added")))
        found.update((start + number, HOME_FOLDER["rule"]) for number, line in enumerate(block, 1) if HOME.search(line))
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
