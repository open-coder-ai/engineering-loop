"""Markdown helpers shared by the engineering-loop check scripts."""
import re
import subprocess
import sys

REQUIREMENT_ID = re.compile(r"^R\d+$")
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
