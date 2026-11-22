"""Markdown helpers shared by the engineering-loop check scripts."""
import fnmatch
import json
import os
import re
import subprocess
import sys

REQUIREMENT_ID = re.compile(r"^R\d+$")
ID_LIKE = re.compile(r"^(?:REQ|R)[-_.\s]?\d[\w.-]*$", re.IGNORECASE)
BUILD_OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_output.json")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


def stop(message):
    """Exit 2 with a message: the input could not be read, so nothing was checked."""
    print(f"error: {message}", file=sys.stderr)
    sys.exit(2)


def read_text(path):
    """Return the file's text, or stop when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError as error:
        stop(f"cannot read {path}: {error.strerror}")


def git(repo, *args):
    """Return the NUL-separated output of a git command as a list, or stop when git fails."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        stop(f"git {' '.join(args)}: {result.stderr.strip()}")
    return [item for item in result.stdout.split("\0") if item]


def section(text, heading):
    """Return the lines under a '## heading' up to the next heading of the same or higher level."""
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(r"^#{1,2} ", line):
            inside = line.strip().lower() == f"## {heading}".lower()
            continue
        if inside:
            lines.append(line)
    return lines


def table_rows(lines):
    """Return the cells of every table body row in the lines, skipping header and separator rows."""
    rows, seen_separator = [], False
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            seen_separator = False
            continue
        cells = [normalise(cell.replace("\\|", "|")) for cell in _CELL_SPLIT.split(stripped.strip("|"))]
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
            seen_separator = True
            continue
        if seen_separator:
            rows.append(cells)
    return rows


def normalise(cell):
    """Collapse runs of whitespace so line wrapping and padding do not count as a wording change."""
    return " ".join(cell.split())


def requirement_rows(text, heading):
    """Return (id, wording) for each requirement row of the table under the heading."""
    return [
        (cells[0], cells[1] if len(cells) > 1 else "")
        for cells in table_rows(section(text, heading))
        if REQUIREMENT_ID.match(cells[0])
    ]


def is_build_output(path, patterns=None):
    """Say whether a path is build output: a segment matches a pattern; a trailing slash means folders only."""
    if patterns is None:
        try:
            with open(BUILD_OUTPUT_FILE, encoding="utf-8") as handle:
                patterns = json.load(handle)["patterns"]
        except (OSError, ValueError, KeyError, TypeError):
            stop(f"{BUILD_OUTPUT_FILE} is not the build-output list")
    segments = path.replace("\\", "/").split("/")
    for pattern in patterns:
        folders_only = pattern.endswith("/")
        candidates = segments[:-1] if folders_only else segments
        if any(fnmatch.fnmatchcase(segment, pattern.rstrip("/")) for segment in candidates):
            return True
    return False


def untracked(repo, build_output=False):
    """Return the files git does not track and no ignore file hides; build output only when asked for."""
    found = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    return found if build_output else [name for name in found if not is_build_output(name)]


def malformed_ids(text, heading):
    """Return the first-column cells under the heading that look like requirement IDs but are not R plus digits."""
    return [
        cells[0]
        for cells in table_rows(section(text, heading))
        if ID_LIKE.match(cells[0]) and not REQUIREMENT_ID.match(cells[0])
    ]
