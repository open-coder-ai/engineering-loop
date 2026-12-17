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


# the driver's own line shapes (project_guard_text.lines): `guard scan: report|enforce, ...`, `guard scan: off (...)`,
# `guard scan: not run (...)`, `guard scan: skipped (...)`. A session's own scan report is a different line: it says
# "layer-2 guard scan" (the build and verify skills), and what follows its colon is not a mode or a driver outcome.
SPEAKS = re.compile(r"(?<!layer-2 )(?<!layer 2 )(?<!layer2 )guard\s*scan[\s*_`]*:[\s*_`]*"
                    r"(?:report|enforce|off|not[\s_-]*run|skipped)\b", re.IGNORECASE)


def forged(lines_):
    """Return the lines in the driver's own `guard scan:` shapes: those speak for the guard scan, a session's do not."""
    return [line.strip() for line in lines_ if SPEAKS.search(line)]
