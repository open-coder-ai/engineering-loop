"""What hides Markdown from a person reading it on GitHub: HTML comments and tags, code fences, indented code."""
import re

from loop_md import fence_marker

UNESCAPED = r"(?:^|(?<=[^\\]))(?P<even>(?:\\\\)*)"  # an even run of backslashes, so what follows is not escaped
CODE_SPAN = r"(?:^|(?<=[^\\]))(?:\\\\)*(?<!`)(?P<ticks>`+)(?!`)[^\n]*?(?<!`)(?P=ticks)(?!`)"  # \` opens none
# a code span is read within one line: across lines, a line that opens an HTML block would end the paragraph first
COMMENT = re.compile(rf"(?P<code>{CODE_SPAN})|{UNESCAPED}<!--(?:.*?-->|.*\Z)", re.S)  # one never closed: to the end
TAG = r"<[A-Za-z][A-Za-z0-9-]*(?:\s+[A-Za-z_:][\w.:-]*(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*\s*/?>"
HTML = re.compile(rf"^ {{0,3}}<(?:[A-Za-z]|/[A-Za-z]|[!?])|{UNESCAPED}(?:<!--|{TAG}|</[A-Za-z][A-Za-z0-9-]*\s*>|<[!?])")
INDENTED = re.compile(r" {4}")


def blank_comment(found):
    """Return a code span as it is, and a comment as the line breaks it held, so line numbers stay."""
    if found.group("code"):
        return found.group("code")
    return found.group("even") + "\n" * found.group(0).count("\n")


def fenced(lines):
    """Return, per line, whether it is inside a fence (its marker lines not counted), and whether it is a marker."""
    inside, markers, fence = [], [], None
    for line in lines:
        marker = fence_marker(line, fence)
        inside.append(bool(fence) and not marker)
        markers.append(bool(marker))
        if marker:
            fence = None if fence else marker
    return inside, markers


def unfenced(text):
    """Return the text with the inside of every fence blanked (its marker lines kept), and the marker flags."""
    lines = text.split("\n")
    inside, markers = fenced(lines)
    return "\n".join("" if hidden else line for line, hidden in zip(lines, inside)), markers


def mask(text):
    """Return the text as GitHub shows its structure: comments and the inside of fences blanked, line numbers kept.

    A fence's own marker lines stay, so a fence inside a block still reads as a line that is not the block's.
    """
    return COMMENT.sub(blank_comment, unfenced(text)[0])


def hiding(text, block=True):
    """Return what in the text a person on GitHub would not see as written: one phrase per kind, in a fixed order.

    block: also code fences and lines indented as code. Comments and tags are read outside code spans and fences.
    """
    kept, markers = unfenced(text)
    found = []
    if any(not one.group("code") for one in COMMENT.finditer(kept)):
        found.append("an HTML comment")
    if any(HTML.search(re.sub(CODE_SPAN, "", line)) for line in COMMENT.sub(blank_comment, kept).split("\n")):
        found.append("HTML (a tag)")
    if block and any(markers):
        found.append("a code fence")
    if block and any(line.strip() and INDENTED.match(line.expandtabs(4)) for line in text.split("\n")):
        found.append("lines indented as code")
    return found
