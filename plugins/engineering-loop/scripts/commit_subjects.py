"""List the commit subjects in a range that are not Conventional Commits headers; a report that refuses nothing.

It exits 0 in every case: a subject it lists, an unreadable repository, a bad range or an over-cap log. Nothing in
the loop reads its output; it is advice for a person.
"""
import argparse
import contextlib
import io
import json
import os
import re
import sys
import unicodedata

import loop_md
from loop_md import console_replace

TYPES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commit_subjects_types.json")
REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./@^~+-]*$")
TYPE = re.compile(r"^[a-z]+$")


class Parser(argparse.ArgumentParser):
    """An argument parser whose usage error is a `cannot check` line and exit 0, like every other outcome."""

    def error(self, message):
        """Print the usage error as `cannot check` and exit 0."""
        print(f"cannot check: {message}")
        sys.exit(0)


def quietly(function, *args):
    """Return (value, None), or (None, message) when the call stops with loop_md.stop or an OSError."""
    captured = io.StringIO()
    try:
        with contextlib.redirect_stderr(captured):
            return function(*args), None
    except SystemExit:
        return None, captured.getvalue().strip().removeprefix("error: ") or "the read stopped"
    except OSError as error:
        return None, error.strerror or str(error)


def header(types):
    """Return the Conventional Commits header pattern for the listed types."""
    return re.compile(r"^(?:" + "|".join(map(re.escape, types)) + r")(\([^()\r\n]+\))?!?: \S")


def load_types(path):
    """Return the type list from the data file, or raise ValueError naming what is wrong with it."""
    text, message = quietly(loop_md.read_text, path)
    if message:
        raise ValueError(message)
    try:
        types = json.loads(text).get("types")
    except (ValueError, AttributeError):
        raise ValueError(f"{path} is not a JSON object") from None
    if not isinstance(types, list) or not types or not all(isinstance(t, str) and TYPE.match(t) for t in types):
        raise ValueError(f"{path} has no list of lowercase type words under \"types\"")
    return types


def parse_range(text):
    """Return (base, head) for a plain `base..head`, or raise ValueError."""
    parts = text.split("..")
    if len(parts) != 2 or not all(REF.match(part) for part in parts):
        raise ValueError(f"{text!r} is not a plain <base>..<head> range")
    return parts


def shown(subject):
    """Return the subject with control and format characters escaped, so it prints as one plain line."""
    return "".join(f"\\u{ord(c):04x}" if unicodedata.category(c) in ("Cc", "Cf") else c for c in subject)


def subjects(repo, base, head):
    """Return [(sha, subject)] for base..head, newest first; raise ValueError naming why git could not list them."""
    argv = ("log", "--no-show-signature", "-z", "--format=%H%x09%s", "--end-of-options", f"{base}..{head}", "--")
    records, message = quietly(loop_md.git, repo, *argv)
    if message:
        raise ValueError(message)
    return [tuple(record.split("\t", 1)) if "\t" in record else (record, "") for record in records]


def main(argv=None):
    """Print each non-conforming subject in the range and a count line; return 0."""
    console_replace()
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", help="the git repository to read")
    parser.add_argument("--range", required=True, dest="span", metavar="BASE..HEAD", help="the commits to read")
    args = parser.parse_args(argv)
    try:
        base, head = parse_range(args.span)
        pattern = header(load_types(TYPES_FILE))
        found = subjects(args.repo, base, head)
    except ValueError as error:
        print(f"cannot check: {shown(' '.join(str(error).split()))}")
        return 0
    listed = [(sha, subject) for sha, subject in found if not pattern.match(subject)]
    for sha, subject in listed:
        print(f"{sha[:12]} {shown(subject)}")
    print(f"{len(listed)} of {len(found)} subjects in {base}..{head} are not Conventional Commits headers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
