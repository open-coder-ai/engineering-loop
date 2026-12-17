"""Check the text of the staged files: controls, tokens, comments and tables (import_spec_publish)."""
import os
import re

import loop_md
from loop_md import stop

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "import_spec_templates")
CONTROL = re.compile(  # controls, bidi and zero-width marks, soft hyphen, variation and tag characters, byte order mark
    "[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\u061c\u00ad"
    "\u180e\ufe00-\ufe0f\ufeff\u3164\U000e0000-\U000e007f]")
TOKEN = re.compile(r"__[A-Z][A-Z_]*__")
# the title holds no tag, no `<!` or `<?`, nothing that closes a comment (`-->`, `--!>`); `a < b`, `< !--` are text
FEATURE_COMMENT = re.compile(
    r"<!-- Imported item: (?:(?!-->|--!>|<[A-Za-z/!?])[^\n]){1,200}\. Confirm the name: the loop runs by it\. -->")
TEMPLATES_OF = {"brief.md": ("brief.md", "reference.md"), "backlog.md": ("backlog.md", "item.md"),
                "rules.md": ("rules.md",), "decisions.md": ("decisions.md",), "preflight.md": ("preflight.md",),
                "human-checks.md": ("human-checks.md",)}
OWN_LINES = {"decisions.md": ("none   <!-- to fill in -->",)}


def template_lines(name):
    """Return the lines (trailing space removed) of the templates the staged file of this name is written from."""
    found = set(OWN_LINES.get(name, ()))
    for each in TEMPLATES_OF.get(name, ()):
        with open(os.path.join(TEMPLATES, each), encoding="utf-8") as handle:
            found.update(line.rstrip() for line in handle.read().splitlines())
    return found


def check_comments(name, text):
    """Stop on a line in or opening a comment that is not, whole, a line of the file's own templates (or, in a
    feature file, the one item comment): text from the source cannot open a comment, nor hide in one."""
    allowed, feature, inside = template_lines(name), name.endswith("feature.md"), False
    for line in text.splitlines():
        row, opens = line.rstrip(), line.count("<!--")
        if opens > 1:
            stop(f"{name} holds a comment the templates do not hold: {row[:60]}")
        if (opens or inside) and row not in allowed and not (feature and FEATURE_COMMENT.fullmatch(row)):
            stop(f"{name} holds a comment the templates do not hold: {row[:60]}")
        inside = "-->" not in row.split("<!--", 1)[-1] if opens else inside and "-->" not in row


def check_text(files):
    """Stop on a staged file holding a control character, a comment the templates do not hold, a template token or a
    table row whose cells do not match its header."""
    for name, data in files.items():
        text = data.decode("utf-8")
        if CONTROL.search(text):
            stop(f"{name} holds a control character; the importer wrote one line of plain text")
        if TOKEN.search(text):
            stop(f"{name} holds a template token ({TOKEN.search(text).group()}): fill it in")
        check_comments(name, text)
        check_tables(name, text)


def cell_count(row):
    """Return the number of cells of a table row: a pipe counts unless a backslash before it is itself unescaped."""
    pipes, escaped = [], False
    for index, char in enumerate(row):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            pipes.append(index)
    return len(pipes) - 1 if pipes[-1] == len(row) - 1 and len(pipes) > 1 else len(pipes)


def check_tables(name, text):
    """Stop when a row of a markdown table (outside a code fence) has another number of cells than its header."""
    header, fence = None, None
    for line in text.splitlines():
        marker = loop_md.fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
        row = line.strip()
        if fence or marker or not row.startswith("|"):
            header = None
            continue
        header = header or cell_count(row)
        if cell_count(row) != header:
            stop(f"{name}: a table row has {cell_count(row)} cells, its header {header}: {row[:80]}")
