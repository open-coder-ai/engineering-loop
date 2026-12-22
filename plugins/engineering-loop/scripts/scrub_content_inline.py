"""How GitHub's Markdown reads the text of a paragraph: its code spans and its raw HTML (scrub_content.py)."""
import bisect
import re

from scrub_content_clock import CLOCK_STEPS, check_clock, clocked
from scrub_content_md import AUTOLINK, CELL_END, INLINE_TAG, blocks, remembered

MAX_TITLE_LINES = 20  # a link title over more lines is not read as one
BREAK = r"(?:\r\n|\r(?!\n)|\n)"  # a line ending: CRLF, a lone CR or LF, as Markdown reads them
LINE_START = r"(?:\A|(?<=[\r\n]))"
NEXT_LINE = rf"[ \t]*{BREAK}(?:[ \t]*>)*[ \t]*"  # one line break, and the next line's quote markers
TITLE_LINE = r"(?:[^{0}\\\r\n]|\\.)*"  # any text on one line but the closing mark
# a title over up to MAX_TITLE_LINES lines, never across a blank one
TITLE_TEXT = TITLE_LINE + rf"(?:{BREAK}(?![ \t]*[\r\n]){TITLE_LINE}){{{{0,{MAX_TITLE_LINES - 1}}}}}"
TITLES = (TITLE_TEXT.format('"'), TITLE_TEXT.format("'"), TITLE_TEXT.format("()"))  # in ", ' and ( ) marks
DEFINITION = re.compile(LINE_START + r"(?:[ \t]*(?:>|[-+*]|\d{1,9}[.)]))*[ \t]*"  # quote and list markers, one reading
                        rf"\[(?!\^)((?:[^\]\\\r\n]|\\.){{1,999}})\]:(?:{NEXT_LINE}|[ \t]*)(?:<[^<>\r\n]*>|[^\s<]\S*)"
                        rf"(?:(?:{NEXT_LINE}|[ \t]+)(?:\"{TITLES[0]}\"|'{TITLES[1]}'"
                        rf"|\({TITLES[2]}\)))?[ \t]*(?:{BREAK}|\Z)")
# the title of an inline link, after its destination
LINK_TITLE = re.compile(r"\s+(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\((?:[^()\\]|\\.)*\))")
MAX_PARENS = 32  # parentheses inside a link destination, as deep as GitHub reads them
SPACES = re.compile(r"\s*")
INLINE_MARK = re.compile(r"[\\`<\[\]]")
BACKTICKS = re.compile(r"`+")
INLINE_OTHER = (("<!--", "-->"), ("<![CDATA[", "]]>"), ("<?", "?>"), ("<!", ">"))


def inline_other(chunk, index, closes):
    """Return the end of the comment, instruction or declaration that starts at index, or None."""
    for opener, close in INLINE_OTHER:
        if chunk.startswith(opener, index):
            if opener == "<!" and not chunk[index + 2:index + 3].isalpha():
                return None
            start = index + (2 if opener == "<!--" else len(opener))
            if closes.get(close, -2) != -1 and closes.get(close, -2) < start:
                closes[close] = chunk.find(close, start)  # found once, not once per opener
            end = closes[close]
            return None if end == -1 else end + len(close)
    return None


def destination_end(chunk, index):
    """Return where the destination of an inline link that starts at index ends, or None when it is not one."""
    if chunk.startswith("<", index):
        end = chunk.find(">", index + 1)
        inner = chunk[index + 1:end]
        return None if end == -1 or "<" in inner or "\n" in inner or "\r" in inner else end + 1
    depth, mark = 0, index
    while index < len(chunk) and chunk[index] > " ":
        if index >= mark:
            check_clock()
            mark = index + CLOCK_STEPS
        if chunk[index] == "\\":
            index += 1
        elif chunk[index] == "(":
            depth += 1
            if depth > MAX_PARENS:
                return None
        elif chunk[index] == ")":
            if not depth:
                break
            depth -= 1
        index += 1
    return None if depth else index


def link_tail(chunk, index):
    """Return where the (destination "title") of an inline link ends, or None: its backticks and < open nothing."""
    if not chunk.startswith("(", index):
        return None
    index = SPACES.match(chunk, index + 1).end()
    end = destination_end(chunk, index)
    if end is None:
        return None
    title = LINK_TITLE.match(chunk, end)
    end = SPACES.match(chunk, title.end() if title else end).end()
    return end + 1 if chunk.startswith(")", end) else None


def code_spans(chunk, base, spans, escaped, raw=None):
    """Add the code spans of a paragraph's text to spans, the offset of each backslash-escaped < to escaped, and to
    raw each (start, end, source) of a tag, comment or declaration GitHub reads as HTML."""
    runs, closes, brackets, images, index, mark, code = {}, {}, [], [], 0, 0, True
    for run in clocked(BACKTICKS.finditer(chunk)):
        runs.setdefault(len(run.group(0)), []).append(run.start())
    while True:
        found = INLINE_MARK.search(chunk, index)
        if found is None:
            return
        index = found.start()
        if index >= mark:  # the position only moves forward
            check_clock()
            mark = index + CLOCK_STEPS
        char = found.group()
        if char == "\\":
            if chunk[index + 1:index + 2] == "<":
                escaped.append(base + index + 1)
            index += 2
        elif char == "[":
            brackets.append(index)
            if chunk[index - 1:index] == "!":
                images.append(index)
            index += 1
        elif char == "]":
            opener = brackets.pop() if brackets else None
            image = bool(images) and images[-1] == opener
            if image:
                images.pop()
            tail = None if opener is None else link_tail(chunk, index + 1)
            if tail is not None and opener is not None and chunk.startswith("^", opener + 1):
                # a footnote reference or a link, which the text alone does not tell: from here on nothing counts
                # as code, so a comment or a hidden tag cannot pass as code
                code = code and "`" not in chunk[index:tail]
                tail = None
            if tail is not None and not image:
                brackets = []  # a link cannot hold a link: the [ still open before it opens none
                images = []
            index = index + 1 if tail is None else tail
        elif char == "<":  # an autolink, a tag or a comment that starts first wins: a backtick in it opens no code span
            link = AUTOLINK.match(chunk, index)
            tag = None if link else INLINE_TAG.match(chunk, index)
            end = link.end() if link else tag.end() if tag else inline_other(chunk, index, closes)
            if end is not None and not link and raw is not None:
                raw.append((base + index, base + end, chunk[index:end]))
            index = index + 1 if end is None else end
        else:
            run = BACKTICKS.match(chunk, index).end()
            closers = runs.get(run - index, []) if code else []
            at = bisect.bisect_left(closers, run)
            if at < len(closers):
                spans.append((base + index, base + closers[at] + run - index))
                index = closers[at] + run - index
            else:
                index = run


def cells(pieces, table):
    """Yield the lists of (offset, content) that are each read as one run of inline text."""
    if not table:
        yield pieces
        return
    for offset, content in clocked(pieces):
        last = 0
        for end in clocked(CELL_END.finditer(content)):
            yield [(offset + last, content[last:end.start()])]
            last = end.end()
        yield [(offset + last, content[last:])]


def read_inline(pieces, literal, html):
    """Add the code of one run of inline text to literal and its raw HTML to html, as offsets in the whole text."""
    chunk = "".join(content for _, content in clocked(pieces))
    if not INLINE_MARK.search(chunk):
        return
    starts, total = [], 0
    for _, content in clocked(pieces):
        starts.append(total)
        total += len(content)

    def place(index):
        """Return the offset in the whole text of an offset in the joined content."""
        at = bisect.bisect_right(starts, index) - 1
        return pieces[at][0] + index - starts[at]

    skipped = 0
    while chunk.startswith("[", skipped) and (definition := DEFINITION.match(chunk, skipped)):
        check_clock()
        skipped = definition.end()
    spans, escaped, raw = [], [], []
    code_spans(chunk[skipped:], skipped, spans, escaped, raw)
    literal += [(place(start), place(end - 1) + 1) for start, end in clocked(spans)]
    literal += [(place(at), place(at) + 1) for at in clocked(escaped)]
    html += [(place(start), place(end - 1) + 1, source) for start, end, source in clocked(raw)]


def markdown_reading(text):
    """Return (sorted literal spans, spans of HTML blocks, sorted (start, end, source) of the HTML in paragraphs).

    Literal spans are what Markdown shows as written: code, and a backslash-escaped <."""
    return remembered(text, "markdown", lambda: read_markdown(text))


def read_markdown(text):
    """Return markdown_reading(text), read afresh."""
    lines, paragraphs, _ = blocks(text)
    literal, html_blocks, raw = [], [], []
    for offset, line, kind in clocked(lines):
        check_clock()
        if kind == "code":
            literal.append((offset, offset + len(line)))
        elif kind == "html":
            if html_blocks and html_blocks[-1][1] == offset:
                html_blocks[-1] = (html_blocks[-1][0], offset + len(line))
            else:
                html_blocks.append((offset, offset + len(line)))
    for pieces, table in clocked(paragraphs):
        for run in cells(pieces, table):
            check_clock()
            read_inline(run, literal, raw)
    return sorted(set(literal)), html_blocks, sorted(raw)


def html_view(text):
    """Return the text as a browser gets its HTML lines: the quote and list markers before them blanked, so a `>`
    that only marks a quote closes nothing. Every offset stays where it was."""
    parts, last = [], 0
    for start, end in clocked(blocks(text)[2]):
        parts += [text[last:start], " " * (end - start)]
        last = end
    return "".join(parts) + text[last:]
