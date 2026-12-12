"""How Markdown reads a text: its lines, code spans and HTML blocks (scrub_content.py)."""
import bisect
import re

from scrub_content_clock import CLOCK_STEPS, check_clock, clocked

ATTR_NAME, ATTR_VALUE = r"[A-Za-z_:][A-Za-z0-9_.:-]*", r"(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\")"
INLINE_TAG = re.compile(rf"<[A-Za-z][A-Za-z0-9-]*(?:\s+{ATTR_NAME}(?:\s*=\s*{ATTR_VALUE})?)*\s*/?>"
                        r"|</[A-Za-z][A-Za-z0-9-]*\s*>")
AUTOLINK = re.compile(r"<[A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*>|<[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9]"
                      r"(?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*>")
CONTAINER = re.compile(r"(?:[ \t]*(?:>|[-+*]|\d{1,9}[.)])(?=[ \t]|$))*[ \t]*")
HTML_START = re.compile(r"<(?:[A-Za-z][A-Za-z0-9-]*(?=[\s/>]|$)|/[A-Za-z]|[!?])")
HTML_ENDS = ((re.compile(r"<(?:script|pre|style|textarea)(?=[\s>]|$)", re.I),
              re.compile(r"</(?:script|pre|style|textarea)>", re.I)),
             (re.compile(r"<!--"), re.compile(r"-->")), (re.compile(r"<\?"), re.compile(r"\?>")),
             (re.compile(r"<!\[CDATA\["), re.compile(r"\]\]>")), (re.compile(r"<![A-Za-z]"), re.compile(r">")))
BACKTICKS = re.compile(r"`+")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PARAGRAPH_BREAK = re.compile(r"^ {0,3}(?:#{1,6}(?:[ \t]|$)|=+[ \t]*$"
                             r"|(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$)")
HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
LIST_ITEM = re.compile(r"^[ \t]{0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$)")


READINGS = {}  # block_lines and markdown_reading of the latest text read, by remembered()
RECEIVED = [None]  # the text as given: Markdown's reading of it is GitHub's; a pass can make new code fences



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


def block_lines(text):
    """Return (offset, line, kind) for each line: kind is html, code, quote, blank or text, as Markdown reads it."""
    return remembered(text, "lines", lambda: read_block_lines(text))


def read_block_lines(text):
    """Return block_lines(text), read afresh."""
    found, offset, html_end, fence, previous, listed = [], 0, None, None, "blank", False
    for line in clocked(text.splitlines(keepends=True)):
        bare = line.rstrip("\r\n")
        kind = "text"
        if html_end is not None:
            kind = "html"
            if html_end == "blank" and not bare.strip():
                kind, html_end = "blank", None
            elif html_end != "blank" and html_end.search(bare):
                html_end = None
        elif fence:
            kind = "code"
            close = FENCE.match(bare)
            if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= len(fence):
                fence = None if not close.group(2).strip() else fence
        elif not bare.strip():
            kind = "blank"
        elif (opening := FENCE.match(bare)) and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
            kind, fence = "code", opening.group(1)
        elif (bare.startswith(("    ", "\t")) and previous in ("blank", "code") and not listed
              and not bare.lstrip().startswith(">")):
            kind = "code"
        else:
            rest = bare[CONTAINER.match(bare).end():]
            if HTML_START.match(rest):
                kind = "html"
                html_end = next((end for start, end in HTML_ENDS if start.match(rest)), "blank")
                if html_end != "blank" and html_end.search(rest[2:]):
                    html_end = None
            elif bare.lstrip().startswith(">"):
                kind = "quote"
        if kind not in ("blank", "html", "code") or kind == "html" and previous != "html":
            listed = bool(LIST_ITEM.match(bare)) or (listed and bare[:1] in (" ", "\t"))
        found.append((offset, line, kind))
        previous = kind if kind != "quote" else "text"
        offset += len(line)
    return found


def code_spans(chunk, base, spans, escaped):
    """Add the code spans of a paragraph's text to spans, and the offset of each backslash-escaped < to escaped."""
    if "`" not in chunk and "\\" not in chunk:
        return  # only a backtick opens a code span and only a backslash escapes a <
    runs, mark = {}, CLOCK_STEPS  # a shorter chunk is part of one step of the caller's clock checks
    for run in re.finditer(r"`+", chunk):
        if run.start() >= mark:
            check_clock()
            mark = run.start() + CLOCK_STEPS
        runs.setdefault(len(run.group(0)), []).append(run.start())
    index, length, mark = 0, len(chunk), CLOCK_STEPS
    while index < length:
        if index >= mark:  # the position only moves forward
            check_clock()
            mark = index + CLOCK_STEPS
        char = chunk[index]
        if char == "\\":
            if chunk[index + 1:index + 2] == "<":
                escaped.append(base + index + 1)
            index += 2
            continue
        if char == "<":  # an autolink or a tag that starts first wins: a backtick in it opens no code span
            found = AUTOLINK.match(chunk, index) or INLINE_TAG.match(chunk, index)
            index = found.end() if found else index + 1
            continue
        if char != "`":
            index += 1
            continue
        run = BACKTICKS.match(chunk, index).end()
        closers = runs.get(run - index, [])
        at = bisect.bisect_left(closers, run)
        if at < len(closers):
            end = closers[at] + run - index
            spans.append((base + index, base + end))
            index = end
        else:
            index = run


def markdown_reading(text, by_line=False):
    """Return (sorted literal spans, sorted html spans): text Markdown shows as written, and raw HTML blocks.

    A code span is looked for within a paragraph, ended at any line that starts another block; by_line looks within
    each line only, a second reading a start tag must also be code in before it is taken as text."""
    return remembered(text, ("markdown", by_line), lambda: read_markdown(text, by_line))


def read_markdown(text, by_line):
    """Return markdown_reading(text, by_line), read afresh."""
    literal, html_spans, escaped, chunk, start, mark = [], [], [], [], 0, 0
    for offset, line, kind in block_lines(text) + [(len(text), "", "blank")]:
        if offset >= mark:  # by position, so the paragraphs code_spans reads between two checks stay short
            check_clock()
            mark = offset + CLOCK_STEPS
        if kind == "text":
            if chunk and (by_line or LIST_ITEM.match(line) or PARAGRAPH_BREAK.match(line)):
                code_spans("".join(chunk), start, literal, escaped)
                chunk = []
            if not chunk:
                start = offset
            chunk.append(line)
            if HEADING.match(line):
                code_spans("".join(chunk), start, literal, escaped)
                chunk = []
            continue
        if chunk:
            code_spans("".join(chunk), start, literal, escaped)
            chunk = []
        if kind == "code":
            literal.append((offset, offset + len(line)))
        elif kind == "html":
            html_spans.append((offset, offset + len(line)))
    literal += [(position, position + 1) for position in clocked(escaped)]
    return sorted(set(literal)), html_spans


def inside(spans, position):
    """Say whether a position falls in one of the sorted, non-overlapping (start, end) spans."""
    at = bisect.bisect_right(spans, (position, float("inf"))) - 1
    return at >= 0 and spans[at][0] <= position < spans[at][1]
