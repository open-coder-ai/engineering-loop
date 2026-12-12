"""The driver's Guard scan blocks in a Markdown file: find them, read a file, spot a line that forges one."""
import re

from project_guard_text import HEADING

BLOCK = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]*" + re.escape(HEADING) + r"[ \t#]*$", re.IGNORECASE)
RECORD_BLOCK = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]*Guard scan[ \t#]*$", re.IGNORECASE)
ANY_HEADING = re.compile(r"^[ \t]{0,3}(#{1,6})(?:[ \t]|$)")


def split_blocks(text, pattern=BLOCK):
    """Return (the lines outside every block the heading pattern names, the lines of each), for any heading level."""
    outside, blocks, level = [], [], None
    for line in text.splitlines():
        found = pattern.match(line)
        heading = ANY_HEADING.match(line)
        if found:
            level = len(found.group(1))
            blocks.append([])
        elif level and heading and len(heading.group(1)) <= level:
            level = None
        if level and not found:
            blocks[-1].append(line)
        elif not level:
            outside.append(line)
    return outside, blocks


def read_text(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


SPEAKS = re.compile(r"guard\s*scan\s*:", re.IGNORECASE)


def forged(lines_):
    """Return the lines that speak for the guard scan: any line with the words `guard scan:` in it."""
    return [line.strip() for line in lines_ if SPEAKS.search(line)]
