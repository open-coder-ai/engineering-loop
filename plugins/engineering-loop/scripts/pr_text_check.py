"""Check a pull-request body file for secret-shaped values and home-folder paths; print line and rule, never text."""
import argparse
import os
import re
import stat
import sys
import time

from guard_checks.base import ChangedFile, compiled, data
from guard_checks.secrets import secret_lines
from loop_md import console_replace, read_text, stop

MAX_SECONDS = 10
PIECE = 2048  # the most characters the shared secret pattern is run on at once; its cost grows with the square
OVERLAP = 256  # a long line is read in windows that overlap by this much, as the guard's own scanner does
SECRET_RULE = "secrets/credential-pattern"  # the guard's check id for the same patterns
HOME_FILE = "home_folder.json"  # in the guardrails data folder: the rule, the pattern and the generic names


def home_hit(line, pattern, generic, route):
    """Say whether a line names a person's home folder: a match whose name is not generic and is not a route."""
    return any(found.group("name").lower() not in generic
               and not re.search(route, line[max(0, found.start() - 32):found.start()])
               for found in pattern.finditer(line))


def pieces(lines):
    """Yield (first line number, text) pieces of at most PIECE characters: whole lines, or windows of a long line."""
    batch, size, first = [], 0, 1
    for number, line in enumerate(lines, 1):
        if len(line) > PIECE:
            if batch:
                yield first, "\n".join(batch)
            batch, size, first = [], 0, number + 1
            for start in range(0, len(line), PIECE - OVERLAP):
                yield number, line[start:start + PIECE]
            continue
        if batch and size + len(line) + 1 > PIECE:
            yield first, "\n".join(batch)
            batch, size, first = [], 0, number
        batch.append(line)
        size += len(line) + 1
    if batch:
        yield first, "\n".join(batch)


def hits(text, deadline):
    """Return the sorted (line number, rule) pairs of a text, or stop when the scan passes the deadline."""
    rules, lines, found = data(HOME_FILE), text.split("\n"), set()
    home, route = compiled(HOME_FILE), rules["route_before"]
    generic = {name.lower() for name in rules["generic_names"]}
    found.update((number, rules["rule"]) for number, line in enumerate(lines, 1)
                 if home_hit(line, home, generic, route))
    for first, piece in pieces(lines):
        if time.monotonic() > deadline:
            stop(f"cannot check: the scan took over {MAX_SECONDS} s")
        found.update((first + number - 1, SECRET_RULE)
                     for number, _ in secret_lines(ChangedFile("body", None, piece, "added")))
    if time.monotonic() > deadline:
        stop(f"cannot check: the scan took over {MAX_SECONDS} s")
    return sorted(found)


def main(argv=None):
    """Read the body file, print each hit's line and rule, and exit 1 on any hit (2: cannot check)."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("body", help="the pull-request body file (a regular file)")
    args = parser.parse_args(argv)
    try:
        regular = stat.S_ISREG(os.stat(args.body).st_mode)
    except OSError as error:
        stop(f"cannot read {args.body}: {error.strerror}")
    if not regular:
        stop(f"cannot check {args.body}: it is not a regular file")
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
