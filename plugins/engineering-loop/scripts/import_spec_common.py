"""Shared reading helpers and the Draft shape for the importers of import_spec.py."""
import os
import re

import check_backlog
from loop_md import fence_marker, read_text, stop

TO_FILL = "to fill in"
LIMIT = check_backlog.DEFAULT_LIMIT
MAX_BYTES = 2_000_000
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029]")
HEADING = re.compile(r"(#{1,6})\s+(.*)")  # one reading, linear: the closing #s are stripped in code
CHECKBOX = re.compile(r"^\s*-\s*\[[ xX]\]\s*(.*)$")
BULLET = re.compile(r"^(\s*)[-*]\s+(.*\S)\s*$")


class Draft:
    """What an import found, in the tool-neutral shape the six files are written from."""

    def __init__(self, name, source):
        """Start an empty draft named for the project and the source it came from."""
        self.name, self.source, self.goal = name, source, ""
        self.users, self.goals, self.not_doing, self.reference, self.questions = [], [], [], [], []
        self.decisions, self.stack, self.deps, self.rules, self.items = [], [], [], [], []

    def ask(self, text):
        """Record one open question, once."""
        if text not in self.questions:
            self.questions.append(text)

    def item(self, title, goal, must, size, goals=()):
        """Add a backlog item; goals are indexes into self.goals."""
        self.items.append({"title": title, "goal": goal, "must": list(must), "size": size, "goals": list(goals)})


def clean(text):
    """Return text on one line with control characters, markdown emphasis and the loop's field separator removed."""
    text = CONTROL.sub(" ", str(text)).replace("**", "").replace("__", "").replace("<!--", "< !--")
    return " ".join(text.replace(" \u00b7 ", " - ").split())


def cell(text):
    """Return text safe inside one table cell."""
    return clean(text).replace("|", "\\|") or TO_FILL


def slug(name):
    """Return the name as lowercase letters and digits with single hyphens, as a project branch needs."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "imported"


def linked(path):
    """Return True for a symbolic link or a Windows junction."""
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path)


def source_files(root, keep):
    """Return the sorted files under root whose name passes keep; a linked or hidden folder is not entered."""
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if not name.startswith(".") and not linked(os.path.join(folder, name))]
        found += [os.path.join(folder, name) for name in names if not name.startswith(".") and keep(name)]
    return sorted(found)


def source_text(path, root=None):
    """Return a source file's text; stop on a link, a file outside root, over 2 MB, or not readable as UTF-8."""
    if os.path.islink(path):
        stop(f"{os.path.basename(path)} is a symbolic link; import the real file")
    if root is not None:
        real, top = os.path.realpath(path), os.path.realpath(root)
        try:
            inside = os.path.normcase(os.path.commonpath([real, top])) == os.path.normcase(top)
        except ValueError:  # on Windows, a file on another drive than the source (a junction to D:)
            inside = False
        if not inside:
            stop(f"{os.path.basename(path)} is outside the source folder (a linked folder); import the real files")
    if os.path.getsize(path) > MAX_BYTES:
        stop(f"{os.path.basename(path)} is over {MAX_BYTES} bytes; it is not a spec this importer reads")
    try:
        return read_text(path)
    except UnicodeDecodeError:
        stop(f"{os.path.basename(path)} is not valid UTF-8; save it as UTF-8 and import again")


def sections(text, level):
    """Return [(title, lines)] for each heading of exactly this level; lines run to the next heading of this level."""
    found, current, fence = [], None, None
    for line in text.splitlines():
        marker = fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
        head = None if fence or marker else HEADING.match(line)
        if head and len(head.group(1)) <= level:
            title = head.group(2).rstrip().rstrip("#").rstrip()
            current = [title, []] if len(head.group(1)) == level else None
            if current:
                found.append(current)
        elif current is not None:
            current[1].append(line)
    return [(title, lines) for title, lines in found]


def find(found, pattern):
    """Return the lines of the first section whose title matches the pattern, or an empty list."""
    return next((lines for title, lines in found if re.search(pattern, title, re.IGNORECASE)), [])


def paragraph(lines):
    """Return the first run of plain text lines as one string."""
    run = []
    for line in lines:
        plain = line.strip() and not re.match(r"^\s*(#|\||[-*]\s|\d+[.)]\s|```|<!--)", line)
        if plain:
            run.append(line.strip())
        elif run:
            break
    return clean(" ".join(run))


def bullets(lines, top=True):
    """Return the text of each bullet line (only the unindented ones when top), a checkbox line left out."""
    found = []
    for line in lines:
        item = BULLET.match(line)
        if item and not CHECKBOX.match(line) and (not top or not item.group(1)):
            found.append(clean(item.group(2)))
    return found


def first_sentence(text):
    """Return the text up to its first full stop followed by a space, at most 240 characters."""
    return re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0][:240]


def table_cells(line):
    """Return the cells of a table row, or None for a separator or a line that is no row."""
    if not line.strip().startswith("|"):
        return None
    cells = [clean(part) for part in line.strip().strip("|").split("|")]
    return None if all(re.fullmatch(r":?-{3,}:?", part) for part in cells) else cells


def significant(text):
    """Return the lowercase words of four letters or more in a text."""
    return {word for word in re.findall(r"[a-z]{4,}", text.lower())}
