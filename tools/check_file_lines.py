"""Refuse a script or tool over the line limit that is not on the shrink-only baseline, or a listed one that grew.

Usage: python3 tools/check_file_lines.py [--root DIR] [--data DIR]

The data is in tools/file_lines/: limit.txt (the limit), scope.txt (one glob a line, from the root) and
baseline/<path>.txt, one small file per listed script holding its line count, so a pull request that splits a
script deletes only its own entry. Lines are counted as `wc -l` does, plus one for a last line with no newline:
a file is its number of "\\n" bytes, and one more when it does not end in "\\n". A CRLF ends a line once; a
lone CR does not end one. Exit 0: every file fits or is listed at no more than its count. Exit 1: a file is over
the limit and not listed, or a listed file is longer than its entry. Exit 2: the data cannot be read.
A listed file that shrank, or that no longer exists, is reported (exit stays 0) so its entry can be lowered or deleted.
"""
import argparse
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def count_lines(path):
    """Return the number of lines in a file: its newlines, plus one for a last line with no newline."""
    with open(path, "rb") as handle:
        data = handle.read()
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def read_text(path):
    """Return the stripped text of a data file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


def read_number(path):
    """Return the positive whole number a data file holds, or raise ValueError naming the file."""
    text = read_text(path)
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise ValueError(f"{path}: expected a positive whole number, found {text[:40]!r}")
    return int(text)


def load_data(data):
    """Return (limit, globs, baseline) from the data folder; baseline maps a repo path to its listed line count."""
    limit = read_number(os.path.join(data, "limit.txt"))
    globs = [line.strip() for line in read_text(os.path.join(data, "scope.txt")).split("\n") if line.strip()]
    if not globs:
        raise ValueError(f"{os.path.join(data, 'scope.txt')}: no glob")
    baseline = {}
    top = os.path.join(data, "baseline")
    for base, _, names in os.walk(top):
        for name in names:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, top).replace(os.sep, "/")
            if not relative.endswith(".txt"):
                raise ValueError(f"{path}: a baseline file must be <path>.txt")
            baseline[relative[:-4]] = read_number(path)
    return limit, globs, baseline


def check(root, data):
    """Return (refusals, notes) for the files under root against the data folder."""
    limit, globs, baseline = load_data(data)
    found = sorted({os.path.relpath(path, root).replace(os.sep, "/")
                    for pattern in globs for path in glob.glob(os.path.join(root, pattern)) if os.path.isfile(path)})
    refusals, notes = [], []
    for name in found:
        lines = count_lines(os.path.join(root, name))
        listed = baseline.get(name)
        if listed is None:
            if lines > limit:
                refusals.append(f"{name}: {lines} lines, over the limit of {limit}, and not on the baseline")
        elif lines > listed:
            refusals.append(f"{name}: {lines} lines, but the baseline lists {listed}: a listed file may not grow")
        elif lines <= limit:
            notes.append(f"{name}: {lines} lines fits the limit of {limit}; delete its baseline entry")
        elif lines < listed:
            notes.append(f"{name}: {lines} lines, below the {listed} listed; lower its baseline entry to {lines}")
    notes += [f"{name}: listed in the baseline ({baseline[name]}) but not found; delete its baseline entry"
              for name in sorted(set(baseline) - set(found))]
    return refusals, notes


def main(argv=None):
    """Run the check; print each refusal and note; return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=os.path.dirname(HERE), help="the repository root (default: this one)")
    parser.add_argument("--data", default=os.path.join(HERE, "file_lines"), help="the data folder")
    args = parser.parse_args(argv)
    try:
        refusals, notes = check(args.root, args.data)
    except (OSError, ValueError) as error:
        print(f"cannot check: {error}", file=sys.stderr)
        return 2
    for line in refusals:
        print(f"REFUSED {line}")
    for line in notes:
        print(f"note {line}")
    print(f"file lines: {len(refusals)} refused, {len(notes)} baseline entries can be lowered or deleted")
    return 1 if refusals else 0


if __name__ == "__main__":
    sys.exit(main())
