"""Markdown reading for the loop_md script helpers: sections, tables and requirement rows."""
import re

REQUIREMENT_ID = re.compile(r"^R\d+$")
ID_LIKE = re.compile(r"^(?:REQ|R)[-_.\s]?\d[\w.-]*$", re.IGNORECASE)
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_DASH_CELL = re.compile(r":?-+:?")
BLOCK_START = re.compile(r"^(?: {0,3}(?:#{1,6}(?:[ \t]|$)|>|[-+*](?:[ \t]|$)|\d{1,9}[.)](?:[ \t]|$)|`{3,}|~{3,}"
                         r"|<[A-Za-z/!?]|(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$)| {4}|\t)")


def fence_marker(line, open_marker):
    """Return the fence marker a line opens (or closes, when one is open), else None; ``` and ~~~ only."""
    found = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
    if not found:
        return None
    marker, rest = found.groups()
    if open_marker is None:
        return None if marker[0] == "`" and "`" in rest else marker
    return marker if marker[0] == open_marker[0] and len(marker) >= len(open_marker) and not rest.strip() else None


# a level 1 or 2 heading as markdown reads it: up to three spaces before it, any blank run after the marks, and an
# optional closing run of marks (`## X ##`); group 1 is the marks, group 2 the heading's text
TOP_HEADING = re.compile(r"^ {0,3}(#{1,2})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")


_TICKS = re.compile(r"`+")


def _closers(line):
    """Return the line's runs of backticks as (start, length, closer): the run that can close a span opened on it.

    A span of k ticks is closed by the first later run of at least k ticks, when that run has exactly k. One pass from
    the right keeps the later runs, each longer than those before it; the last one popped for a run is its closer.
    """
    runs = [(one.start(), one.end() - one.start()) for one in _TICKS.finditer(line)]
    stack, closer = [], [None] * len(runs)
    for at in range(len(runs) - 1, -1, -1):
        while stack and runs[stack[-1]][1] <= runs[at][1]:
            closer[at] = runs[stack.pop()]
        stack.append(at)
    return [(start, size, closer[at]) for at, (start, size) in enumerate(runs)]


def _code_span(start, size, closer):
    """Return (start, end) of the code span that a run of ticks opens, or None; the span the old pattern matched.

    The run is taken whole and ticks are given back until a closer of that length follows: the longest later run that
    is no longer than this one and longer than half of it, else the run's own second half, else one tick later.
    """
    if closer is not None and size // 2 < closer[1]:
        return start, closer[0] + closer[1]
    if size % 2 == 0:
        return start, start + size
    return (start + 1, start + size) if size > 1 else None


def _uncommented(line, in_comment):
    """Return (the line without its HTML comments, whether a comment is still open at its end); code is literal.

    Linear in the line: the code spans are read from the runs of ticks once, and no search starts twice.
    """
    kept, at, pos, runs, index, opener = [], 0, 0, None, 0, -2  # opener: the next comment's start, -1 none, -2 unread
    while True:
        if in_comment:
            end = line.find("-->", at)
            if end < 0:
                return "".join(kept), True
            at = pos = end + 3
            in_comment = False
            continue
        runs = _closers(line) if runs is None else runs
        while True:  # pos moves past each code span, which stays in the line; at is where the kept text starts
            if opener != -1 and opener < pos:
                opener = line.find("<!--", pos)
            while index < len(runs) and runs[index][0] < pos:
                index += 1
            if index == len(runs) or 0 <= opener < runs[index][0]:
                break
            span = _code_span(*runs[index])
            index += 1
            pos = pos if span is None else span[1]
        if opener < 0:
            kept.append(line[at:])
            return "".join(kept), False
        kept.append(line[at:opener])
        at = pos = opener + 4
        in_comment = True


def visible_lines(text):
    """Return the text's lines as GitHub shows them: HTML comments dropped, fenced code kept as written."""
    lines, fence, in_comment = [], None, False
    for line in text.splitlines():
        if not in_comment:
            marker = fence_marker(line, fence)
            if marker:
                fence = None if fence else marker
                lines.append(line)
                continue
            if fence:
                lines.append(line)
                continue
        line, in_comment = _uncommented(line, in_comment)
        lines.append(line)
    return lines


def section(text, heading, raw=False):
    """Return the lines under a '## heading' up to the next heading of the same or higher level; fences are skipped.

    A heading matches when its words do (runs of spaces count as one); an HTML comment is not read, as it is not shown,
    unless raw: a caller that looks for hidden HTML reads the text as written.
    """
    lines, inside, fence = [], False, None
    wanted = " ".join(heading.lower().split())
    text = text.lstrip("\ufeff")  # a BOM before the first heading is no part of it
    for line in (text.splitlines() if raw else visible_lines(text)):
        marker = fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
            if inside:
                lines.append(line)
            continue
        if fence:
            if inside:
                lines.append(line)
            continue
        found = TOP_HEADING.match(line)
        if found:
            inside = len(found.group(1)) == 2 and " ".join((found.group(2) or "").lower().split()) == wanted
            continue
        if inside:
            lines.append(line)
    return lines


def row_cells(line):
    """Return the cells of one table line, one outer pipe each side dropped and an escaped pipe read as a pipe.

    As on GitHub, a row that starts '||' has an empty first cell: the second pipe is not an outer one.
    """
    text = line.strip()
    text = text[1:] if text.startswith("|") else text
    text = text[:-1] if re.search(r"(?<!\\)\|$", text) else text
    return [normalise(cell.replace("\\|", "|")) for cell in _CELL_SPLIT.split(text)]


def table_rows(lines):
    """Return the cells of every table body row in the lines, skipping header and separator rows.

    As on GitHub: a separator row holds a pipe and as many cells of dashes as the line before it (the header, outer
    pipes optional); a body row needs no leading pipe, and the table runs on to a blank line or another block.
    """
    rows, seen_separator, header = [], False, None
    for line in lines:
        stripped = line.strip()
        if seen_separator and stripped and (stripped.startswith("|") or not BLOCK_START.match(line)):
            cells = row_cells(line)
            if not all(_DASH_CELL.fullmatch(cell) for cell in cells):
                rows.append(cells)
            continue
        seen_separator = False
        if header is not None and stripped and _CELL_SPLIT.search(stripped):
            cells = row_cells(line)
            if len(cells) == len(row_cells(header)) and all(_DASH_CELL.fullmatch(cell) for cell in cells):
                seen_separator, header = True, None
                continue
        # the header's cells are read only when the next line could be its separator row
        header = line if stripped and (stripped.startswith("|") or not BLOCK_START.match(line)) else None
    return rows


def normalise(cell):
    """Collapse runs of whitespace so line wrapping and padding do not count as a wording change."""
    return " ".join(cell.split())


MIN_COPY = 24  # a spec wording at least this long, found in a plan or verify row, is a copy: name it by ID instead


def copies_wording(wording, cells):
    """Say whether a row's cells after its ID repeat the spec's wording, whole or by its first 40 characters."""
    wording, row = normalise(wording), normalise(" ".join(cells[1:]))
    return len(wording) >= MIN_COPY and (wording in row or (len(wording) >= 40 and wording[:40] in row))


def requirement_rows(text, heading):
    """Return (id, wording) for each requirement row of the table under the heading."""
    return [
        (cells[0], cells[1] if len(cells) > 1 else "")
        for cells in table_rows(section(text, heading))
        if REQUIREMENT_ID.match(cells[0])
    ]


def malformed_ids(text, heading):
    """Return the first-column cells under the heading that look like requirement IDs but are not R plus digits."""
    return [
        cells[0]
        for cells in table_rows(section(text, heading))
        if ID_LIKE.match(cells[0]) and not REQUIREMENT_ID.match(cells[0])
    ]
