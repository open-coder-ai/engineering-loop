"""How GitHub's Markdown reads a text's blocks: quotes, lists, code, HTML and paragraphs (scrub_content.py)."""
import bisect
import re

from scrub_content_clock import check_clock, clocked

ATTR_NAME, ATTR_VALUE = r"[A-Za-z_:][A-Za-z0-9_.:-]*", r"(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\")"
INLINE_TAG = re.compile(rf"<[A-Za-z][A-Za-z0-9-]*(?:\s+{ATTR_NAME}(?:\s*=\s*{ATTR_VALUE})?)*\s*/?>"
                        r"|</[A-Za-z][A-Za-z0-9-]*\s*>")
AUTOLINK = re.compile(r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*>|<[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9]"
                      r"(?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*>")
BLOCK_NAMES = ("address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|"
               "div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|"
               "legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|"
               "tbody|td|tfoot|th|thead|title|tr|track|ul")
RAW_NAMES = "script|pre|style|textarea"
# (what starts an HTML block, what ends it): the end None is the next blank line
HTML_ENDS = ((re.compile(rf"<(?:{RAW_NAMES})(?=[ \t>]|$)", re.I), re.compile(rf"</(?:{RAW_NAMES})>", re.I)),
             (re.compile(r"<!--"), re.compile(r"-->")), (re.compile(r"<\?"), re.compile(r"\?>")),
             (re.compile(r"<!\[CDATA\["), re.compile(r"\]\]>")), (re.compile(r"<![A-Za-z]"), re.compile(r">")),
             (re.compile(rf"</?(?:{BLOCK_NAMES})(?=[ \t]|/?>|$)", re.I), None))
LONE_TAG = re.compile(rf"(?!</?(?:{RAW_NAMES})(?![A-Za-z0-9-]))(?:{INLINE_TAG.pattern})[ \t]*$", re.I)
LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z")  # CRLF, a lone CR or LF end a line, and nothing else does
FENCE = re.compile(r"(`{3,}|~{3,})(.*)$")
LIST_MARKER = re.compile(r"(?:[-+*]|(\d{1,9})[.)])(?=[ \t]|$)")
THEMATIC = re.compile(r"(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
SETEXT = re.compile(r"(?:=+|-+)[ \t]*$")
HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
LIST_ITEM = re.compile(r"^[ \t]{0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$)")
TABLE_RULE = re.compile(r":?-+:?")  # one cell of the line under a table's header
CELL_END = re.compile(r"(?<!\\)\|")
MARKER_STARTS = frozenset(">-+*0123456789")  # what a quote or list marker begins with
BLOCK_STARTS = frozenset("`~#<=-*_")  # what any other block begins with: a line of plain words is none of them
MAX_DEPTH = 50  # quotes and lists inside one another; a marker deeper than this is read as text

READINGS = {}  # block_lines and markdown_reading of the latest text read, by remembered()


def remembered(text, key, read):
    """Return read() for this text, read once: a pass reads the same text up to six times. Only the latest text's
    readings are kept, and a reading the callers share is never changed by them."""
    check_clock()
    if READINGS.get("text") != text:
        READINGS.clear()
        READINGS["text"] = text
    if key not in READINGS:
        READINGS[key] = read()
    return READINGS[key]


class Blocks:
    """The open quotes, list items and leaf block while the lines are read one by one."""

    def __init__(self):
        self.open, self.leaf, self.paragraph, self.chunks = [], None, [], []
        self.content = 0  # where the current line's text starts, past its quote and list markers

    def close(self, depth=None):
        """End the leaf block, and every container past depth."""
        if self.paragraph:
            self.chunks.append((self.paragraph, self.leaf == "table"))
            self.paragraph = []
        self.leaf = None
        if depth is not None:
            del self.open[depth:]


def indent(line, pos, column):
    """Return (offset of the first character that is no space or tab, its column), from pos at column."""
    while pos < len(line) and line[pos] in " \t":
        column += 4 - column % 4 if line[pos] == "\t" else 1
        pos += 1
    return pos, column


def continued(state, line):
    """Return (count of open containers the line continues, offset, column) after their markers."""
    pos, column = 0, 0
    for count, width in enumerate(state.open):
        first, at = indent(line, pos, column)
        if width is None:  # a quote
            if at - column > 3 or line[first:first + 1] != ">":
                return count, pos, column
            pos, column = first + 1, at + 1
            if line[pos:pos + 1] in (" ", "\t"):
                pos, column = pos + 1, column + 1
        elif first >= len(line):
            pos, column = first, at
        elif at - column >= width:
            while column < at and width > 0:
                step = 4 - column % 4 if line[pos] == "\t" else 1
                pos, column, width = pos + 1, column + step, width - step
        else:
            return count, pos, column
    return len(state.open), pos, column


def opened(state, line, matched, pos, column):
    """Open the quotes and list items the line starts; return (containers matched, offset, column)."""
    while len(state.open) < MAX_DEPTH:
        first, at = indent(line, pos, column)
        if at - column > 3 or first >= len(line) or line[first] not in MARKER_STARTS:
            break
        if line[first] == ">":
            state.close(matched)
            state.open.append(None)
            matched, pos, column = matched + 1, first + 1, at + 1
            if line[pos:pos + 1] in (" ", "\t"):
                pos, column = pos + 1, column + 1
            continue
        marker = LIST_MARKER.match(line, first)
        if marker is None or THEMATIC.match(line, first):
            break
        after = marker.end()
        rest, end = indent(line, after, at + after - first)
        interrupts = state.paragraph and matched == len(state.open)
        if interrupts and (rest >= len(line) or marker.group(1) not in (None, "1")):
            break
        gap = end - (at + after - first)
        if rest >= len(line) or gap > 4:
            rest, end = after + (line[after:after + 1] in (" ", "\t")), at + after - first + 1
        state.close(matched)
        state.open.append(end - column)
        matched, pos, column = matched + 1, rest, end
        check_clock()
    return matched, pos, column


def leaf_line(state, line, offset, matched, pos, column):
    """Read the line past its containers and return its kind: html, code, quote, blank or text."""
    first, at = indent(line, pos, column)
    rest, deep = line[first:], at - column >= 4
    if not rest:
        state.close(matched)
        return "blank"
    if deep and not state.paragraph:
        state.close(matched)
        return "code"
    if not deep and rest[0] in BLOCK_STARTS:
        fence = FENCE.match(rest)
        if fence and not (fence.group(1)[0] == "`" and "`" in fence.group(2)):
            state.close(matched)
            state.leaf = ("fence", fence.group(1))
            return "code"
        if HEADING.match(rest):
            state.close(matched)
            state.chunks.append(([(offset + first, rest)], False))
            return "text"
        starts = HTML_ENDS if rest[0] == "<" else ()
        end = next((end or "blank" for start, end in starts if start.match(rest)), None)
        if end is None and not state.paragraph and LONE_TAG.match(rest):
            end = "blank"
        if end is not None:
            state.close(matched)
            state.leaf = None if end != "blank" and end.search(rest, 2) else ("html", end)
            return "html"
        if state.paragraph and matched == len(state.open) and SETEXT.match(rest):
            state.close()
            return "text"
        if THEMATIC.match(rest):
            state.close(matched)
            return "text"
    if not state.paragraph:
        state.close(matched)
    elif state.leaf != "table" and starts_table(state.paragraph[-1][1], rest):
        header = state.paragraph.pop()  # the lines above the header are a paragraph of their own
        state.close()
        state.leaf, state.paragraph = "table", [header]
    state.paragraph.append((offset + first, line[first:]))
    return "quote" if None in state.open else "text"


def row_cells(row):
    """Return the cells of one table line."""
    found = [cell.strip(" \t\r\n") for cell in CELL_END.split(row.strip(" \t\r\n"))]
    if len(found) > 1 and not found[0]:
        del found[0]
    if len(found) > 1 and not found[-1]:
        del found[-1]
    return found


def starts_table(header, rule):
    """Say whether the two lines open a table: as many cells in each, and dashes in every one below."""
    if "|" not in header or "-" not in rule:
        return False
    below = row_cells(rule)
    return all(TABLE_RULE.fullmatch(cell) for cell in clocked(below)) and len(below) == len(row_cells(header))


def read_line(state, line, offset):
    """Return the kind of one line (without its ending) and move the open blocks past it."""
    matched, pos, column = continued(state, line)
    state.content = pos
    if isinstance(state.leaf, tuple):
        kind, end = state.leaf
        if matched == len(state.open):
            first, at = indent(line, pos, column)
            if kind == "fence":
                close = FENCE.match(line, first)
                if (close and at - column <= 3 and close.group(1)[0] == end[0] and len(close.group(1)) >= len(end)
                        and not close.group(2).strip(" \t")):
                    state.leaf = None
                return "code"
            if end == "blank" and first >= len(line):
                state.leaf = None
                return "blank"
            if end != "blank" and end.search(line, pos):
                state.leaf = None
            return "html"
        state.close(matched)
    matched, pos, column = opened(state, line, matched, pos, column)
    state.content = pos
    return leaf_line(state, line, offset, matched, pos, column)


def read_blocks(text):
    """Return (lines, paragraphs, markers): (offset, line, kind) of each line, ([(offset, content)], is a table) of
    each paragraph, and the (start, end) of the quote and list markers before the text of each HTML line."""
    state, lines, markers = Blocks(), [], []
    for found in clocked(LINE.finditer(text)):
        check_clock()
        line = found.group()
        lines.append((found.start(), line, read_line(state, line.rstrip("\r\n"), found.start())))
        if lines[-1][2] == "html" and state.content:
            markers.append((found.start(), found.start() + state.content))
        if state.paragraph:  # keep the line ending, so the lines of a paragraph stay apart
            start, content = state.paragraph[-1]
            if start >= found.start():
                state.paragraph[-1] = (start, content + line[len(line.rstrip("\r\n")):])
    state.close()
    return lines, state.chunks, markers


def blocks(text):
    """Return read_blocks(text), read once."""
    return remembered(text, "blocks", lambda: read_blocks(text))


def block_lines(text):
    """Return (offset, line, kind) for each line: kind is html, code, quote, blank or text, as Markdown reads it."""
    return blocks(text)[0]


def inside(spans, position):
    """Say whether a position falls in one of the sorted, non-overlapping (start, end) spans."""
    at = bisect.bisect_right(spans, (position, float("inf"))) - 1
    return at >= 0 and spans[at][0] <= position < spans[at][1]
