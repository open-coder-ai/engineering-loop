"""Strip hidden and invisible text from untrusted input (stdin to stdout) and report what was removed.

Known limits: link titles, a code fence's info string, <svg>, <textarea>, <math> and YAML front matter are
left in, and so is text hidden only by rendering. Among those left in:
- a colour that matches the background, or a transparent one: rgba(0,0,0,0), #0000, #ffffff00;
- near-zero values: scale(0.0001), font-size:0.0001px or 1px, opacity:0.001;
- height:0 without overflow:hidden; line-height:0 with it; the screen-reader-only width:1px;height:1px;
  overflow:hidden;
- translateX(-9999px), a negative offset under three digits, filter:opacity(0), clip-path:polygon(...) and an
  inset under 50%;
- a <style> class rule, CSS variables, transform:matrix(...) and a value built with calc(...).
A hidden <p> or <li> that is never closed also removes the visible text after it.
A line ends at CRLF, LF or a lone CR, as Markdown reads them.
An unused link reference definition whose label spans lines, or whose title spans more than MAX_TITLE_LINES lines,
is left in; so is image alt text that a blank line splits (Markdown does not read that as an image either).
A scrub reduces the surface; it does not remove prompt injection.
"""
import argparse
import bisect
import html
import itertools
import re
import sys
import time
import unicodedata
from collections import Counter

MAX_BYTES = 1 << 20
MAX_PASSES = 50
MAX_SECONDS = 5  # of CPU time: a busy machine slows a scrub down, it does not make the input harder
MAX_WALL_SECONDS = 8  # however busy the machine, a scrub ends by then
CLOCK_STEPS = 1024  # loop steps (or characters) between two clock checks: one check per step costs more than it
MAX_TITLE_LINES = 20  # a link title over more lines is not read as one
BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
ZERO_WIDTH = frozenset(
    "\u00ad\u034f\u115f\u1160\u180e\u200b\u200c\u200d"
    "\u2060\u2061\u2062\u2063\u2064\u3164\ufeff\uffa0"
)
KEPT_CONTROLS = frozenset("\t\n\r")
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
RAW_HIDDEN = frozenset(("script", "style", "template", "noscript"))
KEPT_ATTRIBUTES = frozenset(("href", "src", "open"))
ZERO = r"[-+]?(?:0+(?:\.0*)?|\.0+)(?![\d.])"  # 0, -0, 00, 0.0, .0, 0. with any unit after it; not 0.5 or 05
ZERO_UNIT = ZERO + r"[a-z%]*"
START = r"(?<![\w-])"  # a whole property name: color, not background-color
HIDDEN_STYLE = re.compile(
    rf"display:none|visibility:(?:hidden|collapse)|font-size:{ZERO}|opacity:(?:{ZERO}|-)"
    rf"|scale[xyz]?\((?:[^),]*[, ])?{ZERO}|scale3d\((?:[^),]*[, ])?{ZERO}|{START}scale:(?:[^; ]+ )?{ZERO}"
    rf"|clip:rect\((?:{ZERO_UNIT}[, ]?){{4}}\)|clip-path:(?:inset\((?:[5-9]\d|\d{{3,}})(?:\.\d*)?%"
    rf"|(?:circle|ellipse)\({ZERO})|{START}color:transparent|{START}(?:left|top|right|text-indent):-\d{{3,}}|\\")
COLLAPSED = re.compile(rf"{START}(?:max-)?(?:height|width):{ZERO_UNIT}(?![^;!])")
OVERFLOW_HIDDEN = re.compile(rf"{START}overflow(?:-[xy])?:(?:hidden|clip)")
ATTRIBUTE = re.compile(r"([^\s\"'<>/=]+)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?")
ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*)(;?)")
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
BRACKET = re.compile(rf"\\.|\[|\]|{BREAK}[ \t]*[\r\n]", re.DOTALL)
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
BRACKET_RUN = re.compile(r"\[(?:[^\[\]\\]|\\.)*")  # a [ and the text a link label may hold after it
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PARAGRAPH_BREAK = re.compile(r"^ {0,3}(?:#{1,6}(?:[ \t]|$)|=+[ \t]*$"
                             r"|(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$)")
HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
LIST_ITEM = re.compile(r"^[ \t]{0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$)")
COMMENT_LINE = re.compile(LINE_START + r"[ \t]{0,3}\[[^\]\r\n]*\]:[ \t]*(?:#|<>)"
                          r"(?:[ \t]+(?:\([^\r\n]*\)|\"[^\r\n]*\"|'[^\r\n]*'))?[ \t]*(?=[\r\n]|\Z)",
                          re.MULTILINE)


class Refused(Exception):
    """The input cannot be scrubbed with certainty, so nothing is passed through."""


def char_kind(char):
    """Return the kind of hidden character this is, or None for a character that stays."""
    code = ord(char)
    if char in BIDI:
        return "bidi_control"
    if 0xE0000 <= code <= 0xE007F:
        return "tag_character"
    if 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF:
        return "variation_selector"
    if char in ZERO_WIDTH:
        return "zero_width"
    category = unicodedata.category(char)
    if category == "Cc" and char not in KEPT_CONTROLS:
        return "control_character"
    if category in ("Cf", "Co"):
        return "other_invisible"
    return None


def drop_characters(text, found):
    """Remove every hidden character from the text, counting each by kind."""
    hidden = {}
    for char, count in clocked(Counter(text).items()):
        kind = char_kind(char)
        if kind:
            found[kind] = found.get(kind, 0) + count
            hidden[ord(char)] = None
    return text.translate(hidden) if hidden else text


def drop_entities(text, found):
    """Remove character references (&#8203; &zwj;) that stand for a hidden character; others stay."""
    calls = [0]

    def swap(match):
        """Return an empty string when the reference decodes to hidden characters only."""
        if not calls[0] % CLOCK_STEPS:
            check_clock()
        calls[0] += 1
        name, semicolon = match.groups()
        if not semicolon and not name.startswith("#"):
            return match.group(0)
        decoded = html.unescape(match.group(0))
        if decoded == match.group(0):
            return decoded
        if name.startswith("#") and decoded == "�" or decoded and all(char_kind(char) for char in decoded):
            found["hidden_entity"] = found.get("hidden_entity", 0) + 1
            return ""
        return match.group(0)
    return ENTITY.sub(swap, text)


def drop_comments(text, found):
    """Remove HTML comments (an unterminated one to the end) and other <!...> or <?...> declarations."""
    out, position, other = [], 0, -2
    while True:
        check_clock()
        start = text.find("<!", position)
        if other != -1 and other < position:
            other = text.find("<?", position)
        if other != -1 and (start == -1 or other < start):
            start = other
        if start == -1:
            out.append(text[position:])
            return "".join(out)
        out.append(text[position:start])
        close = "-->" if text.startswith("<!--", start) else ">"
        end = text.find(close, start + 2)
        found["html_comment"] = found.get("html_comment", 0) + 1
        if end == -1:
            return "".join(out)
        position = end + len(close)


TAG_BODY = re.compile(r"""(?:[^"'<>]+|"[^"]*(?:"|\Z)|'[^']*(?:'|\Z))*""")


def tokenize(text):
    """Return the text as ('text', s) and ('tag', closing, name, attributes, selfclosing, raw) pieces."""
    pieces, position, length, mark = [], 0, len(text), 0
    while position < length:
        start = text.find("<", position)
        while start != -1 and not (start + 1 < length and (text[start + 1].isalpha() or text[start + 1] == "/")):
            if start >= mark:  # a position in the text only moves forward
                check_clock()
                mark = start + CLOCK_STEPS
            start = text.find("<", start + 1)
        if start == -1:
            pieces.append(("text", text[position:]))
            break
        if start > position:
            pieces.append(("text", text[position:start]))
        index = TAG_BODY.match(text, start + 1).end()  # to the first < or > outside a quoted value
        if index >= mark:  # one match is a linear scan in C; the check comes once per tag, not once per match step
            check_clock()
            mark = index + CLOCK_STEPS
        if index >= length or text[index] == "<":
            if index >= length:
                pieces.append(("unterminated", text[start:]))
                break
            pieces.append(("broken", text[start:index]))
            position = index
            continue
        raw = text[start:index + 1]
        body = raw[1:-1]
        closing = body.startswith("/")
        body = body[1:] if closing else body
        selfclosing = body.endswith("/")
        body = body[:-1] if selfclosing else body
        named = re.match(r"[A-Za-z][^\s/]*", body)
        if named:
            pieces.append(("tag", closing, named.group(0).lower(), body[named.end():], selfclosing, raw))
        else:
            pieces.append(("bogus", raw))
        position = index + 1
    return pieces


DEADLINE = [None]  # (CPU time, wall time) by which the scrub refuses, or None for no limit
cpu_clock, wall_clock = time.process_time, time.monotonic  # module names, so a test can set the time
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


def check_clock():
    """Refuse when the scrub has run past its time limit; called inside every long loop."""
    if DEADLINE[0] is None:
        return
    cpu_end, wall_end = DEADLINE[0]
    if cpu_clock() > cpu_end:
        raise Refused(f"used over {MAX_SECONDS} seconds of CPU time")
    if wall_clock() > wall_end:
        raise Refused(f"took over {MAX_WALL_SECONDS} seconds")


def clocked(items):
    """Return the items of a loop over the input, checking the clock before each CLOCK_STEPS of them."""
    rest = iter(items)

    def chunks():
        """Yield the items CLOCK_STEPS at a time, after a clock check."""
        while True:
            check_clock()
            chunk = list(itertools.islice(rest, CLOCK_STEPS))
            if not chunk:
                return
            yield chunk
    return itertools.chain.from_iterable(chunks())


def strip_css(text):
    """Return a style value with its /* */ comments removed, whitespace dropped around punctuation, else one space."""
    parts, position = [], 0
    while True:
        check_clock()
        start = text.find("/*", position)
        if start == -1:
            break
        end = text.find("*/", start + 2)
        if end == -1:
            break
        parts.append(text[position:start])
        position = end + 2
    parts.append(text[position:])
    return re.sub(r"\s*([:;,()!])\s*", r"\1", re.sub(r"\s+", " ", "".join(parts))).strip()


def hidden_style(style):
    """Say whether a style value hides its element: one hiding declaration, or a zero size with overflow hidden."""
    return bool(HIDDEN_STYLE.search(style) or COLLAPSED.search(style) and OVERFLOW_HIDDEN.search(style))


def is_hidden(name, attributes):
    """Return a reason this element is hidden from a reader, else None."""
    if name in RAW_HIDDEN:
        return "hidden_block"
    unopened = name == "details"
    for count, (attr, value) in enumerate(ATTRIBUTE.findall(attributes), 1):
        if not count % CLOCK_STEPS:  # one tag can hold the whole input
            check_clock()
        attr = attr.lower()
        text = html.unescape(value.strip("\"'")).lower()
        if attr == "hidden" or attr == "type" and text == "hidden" and name == "input":
            return "hidden_block"
        if attr == "open":
            unopened = False
        if attr == "aria-hidden" and text.strip() == "true" or name == "font" and attr == "size" \
                and re.fullmatch(r"\s*[-+]?0+\s*", text):
            return "hidden_block"
        if attr == "style" and hidden_style(strip_css(text)):
            return "hidden_block"
    return "hidden_block" if unopened else None


def clean_tag(piece, found):
    """Return the tag with every attribute but href and src removed."""
    _, closing, name, attributes, selfclosing, raw = piece
    if closing:
        return f"</{name}>"
    kept = []
    for count, (attr, value) in enumerate(ATTRIBUTE.findall(attributes), 1):
        if not count % CLOCK_STEPS:  # one tag can hold the whole input
            check_clock()
        if attr.lower() in KEPT_ATTRIBUTES:
            kept.append(f" {attr}={value}" if value else f" {attr}")
        else:
            found["html_attribute"] = found.get("html_attribute", 0) + 1
    result = f"<{name}{''.join(kept)}{'/' if selfclosing else ''}>"
    return raw if result == raw else result


def drop_hidden_blocks(text, found):
    """Remove hidden HTML elements with their content, and every attribute but href and src from the rest."""
    pieces, out, index, broken = tokenize(text), [], 0, 0
    literal, raw_html = markdown_reading(text)
    line_literal = markdown_reading(text, by_line=True)[0] if text == RECEIVED[0] else []
    starts, offset = [], 0
    for piece in clocked(pieces):
        starts.append(offset)
        offset += len(piece[5] if piece[0] == "tag" else piece[1])
    while index < len(pieces):
        check_clock()
        piece, at = pieces[index], starts[index]
        index += 1
        if piece[0] == "unterminated":
            found["hidden_block"] = found.get("hidden_block", 0) + 1
            del out[len(out) - broken:]
            break
        if piece[0] in ("text", "broken"):
            out.append(piece[1])
            broken = broken + 1 if piece[0] == "broken" else 0
            continue
        broken = 0
        if piece[0] == "bogus":
            found["html_comment"] = found.get("html_comment", 0) + 1
            continue
        _, closing, name, attributes, selfclosing, _raw = piece
        shows_tag = inside(literal, at) and inside(line_literal, at)  # code in both readings of the text as given
        reason = None if closing or shows_tag else is_hidden(name, attributes)
        if not reason:
            shown = inside(literal, at) or not inside(raw_html, at) and not INLINE_TAG.fullmatch(_raw)
            out.append(_raw if shown else clean_tag(piece, found))  # text Markdown shows as written stays
            continue
        found[reason] = found.get(reason, 0) + 1
        if name in VOID:
            continue
        depth, steps = 1, 0
        while index < len(pieces) and depth:
            steps += 1
            if not steps % CLOCK_STEPS:
                check_clock()
            nxt = pieces[index]
            index += 1
            if nxt[0] == "tag" and nxt[2] == name:  # <div/> opens a div: HTML ignores "/" on a non-void tag
                if inside(literal, starts[index - 1]) and (nxt[1] or inside(line_literal, starts[index - 1])):
                    continue  # a tag Markdown shows as text (code, a backslash) does not open or close the element
                depth += -1 if nxt[1] else 1
    return "".join(out)


def label(text):
    """Return a link label as Markdown matches it: case folded, runs of whitespace made one space."""
    return " ".join(text.split()).casefold()


def bracket_pairs(text):
    """Return {offset of each unescaped '[': offset of the ']' that closes it}; a blank line closes none.

    A bracket in code (a code span or block) is text, so it neither opens nor closes."""
    pairs, open_at, literal = {}, [], markdown_reading(text)[0]
    for match in clocked(BRACKET.finditer(text)):
        token = match.group()
        if token in "[]" and inside(literal, match.start()):
            continue
        if token == "[":
            open_at.append(match.start())
        elif token == "]" and open_at:
            pairs[open_at.pop()] = match.start()
        elif token[0] in "\r\n":
            open_at = []
    return pairs


def drop_image_alt(text, labels=frozenset()):
    """Return (text with the alt text of each ![alt](url), ![alt][ref] or defined ![ref] image removed, count).

    The alt text ends at the bracket that balances its own, so nested [x] and escaped \\] stay inside it."""
    if "![" not in text:
        return text, 0
    out, position, alts, pairs = [], 0, 0, bracket_pairs(text)
    for found in clocked(re.finditer(r"!\[", text)):
        start = found.start()
        close = pairs.get(start + 1)
        if start < position or close is None:
            continue
        if close > start + 2 and (text[close + 1:close + 2] in ("(", "[") or label(text[start + 2:close]) in labels):
            out.append(text[position:start + 2])
            position = close
            alts += 1
    out.append(text[position:])
    return "".join(out), alts


def definitions(text):
    """Return (start, end, label) of each link reference definition Markdown reads: not in code or HTML, and not a
    paragraph's continuation line."""
    found, previous, defined, taken = [], None, False, 0
    for offset, line, kind in clocked(block_lines(text)):
        if offset < taken:  # a line of a definition that started above: its destination or title
            continue
        match = DEFINITION.match(text, offset) if kind in ("text", "quote") else None
        opens = (previous is None or previous[1] in ("blank", "html", "code") or defined or LIST_ITEM.match(line)
                 or HEADING.match(previous[0]) or kind == "quote" != previous[1])
        defined = bool(match and opens)
        if defined:
            taken = max(match.end(), offset + len(line))
            found.append((offset, taken, label(match.group(1))))
        previous = (line, kind)
    return found


def bracketed(text):
    """Yield (start, inner text) of each [label] that BRACKET_RUN followed by a ] matches, left to right, as
    re.finditer of the joined pattern does, in linear time where that regex is quadratic on a run of backslash-[.

    The run after a [ is the same whichever [ inside it a try starts from, so a run that ends at no ] fails every [
    inside it and the next try starts at the run's end."""
    position, mark = text.find("["), 0
    while position != -1:
        if position >= mark:  # the position only moves forward
            check_clock()
            mark = position + CLOCK_STEPS
        end = BRACKET_RUN.match(text, position).end()
        if text.startswith("]", end):
            yield position, text[position + 1:end]
            position = text.find("[", end + 1)
        else:
            position = text.find("[", end)


def drop_definitions(text, found_lines):
    """Return (text without the link reference definitions no link or image uses, count): Markdown shows none.

    A label written inside code is not a use."""
    if not found_lines:
        return text, 0
    pieces, last = [], 0
    for start, end, _ in clocked(found_lines):
        pieces.append(text[last:start])
        last = end
    rest = "".join(pieces) + text[last:]
    literal = markdown_reading(rest)[0]
    used = {label(name) for start, name in bracketed(rest) if not inside(literal, start)}
    parts, last, count = [], 0, 0
    for start, end, name in clocked(found_lines):
        if name not in used:
            piece = text[start:end]
            ending = next((end for end in ("\r\n", "\r", "\n") if piece.endswith(end)), "")
            parts.append(text[last:start] + ending)
            last, count = end, count + 1
    return "".join(parts) + text[last:], count


def drop_markdown(text, found):
    """Remove markdown comments ([//]: # (x)), unused link definitions and the alt text of images."""
    text, hits = COMMENT_LINE.subn("", text)
    found_lines = definitions(text)
    text, alts = drop_image_alt(text, {name for _, _, name in clocked(found_lines)})
    found_lines = definitions(text) if alts else found_lines
    text, unused = drop_definitions(text, found_lines)
    hits += unused
    for kind, count in (("markdown_comment", hits), ("image_alt_text", alts)):
        if count:
            found[kind] = found.get(kind, 0) + count
    return text


def scrub(text):
    """Return (cleaned text, counts by kind), repeating every step until nothing more changes."""
    found = {}
    DEADLINE[0], RECEIVED[0] = (cpu_clock() + MAX_SECONDS, wall_clock() + MAX_WALL_SECONDS), text
    READINGS.clear()
    for _ in range(MAX_PASSES):
        check_clock()
        before = text
        for step in (drop_characters, drop_entities, drop_comments, drop_hidden_blocks, drop_markdown):
            text = step(text, found)
        if text == before:
            return text, found
    raise Refused(f"still changing after {MAX_PASSES} passes")


def report_line(found):
    """Return the one-line report of what was removed."""
    detail = ", ".join(f"{kind}={count}" for kind, count in sorted(found.items()))
    return f"scrub: removed {sum(found.values())} item(s)" + (f": {detail}" if detail else "")


def main(argv=None):
    """Scrub stdin to stdout and report the count on stderr; exit 2 and print no text when it cannot be done."""
    parser = argparse.ArgumentParser(
        description="Strip hidden and invisible text from untrusted input read on stdin. The cleaned text goes to "
                    "stdout, the count removed to stderr. Exit 0: scrubbed (even if items were removed). Exit 2: "
                    "refused (not valid UTF-8, too large, or unstable); nothing is printed on stdout.")
    parser.parse_args(argv)
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise Refused(f"input is over {MAX_BYTES} bytes")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as error:
            raise Refused(f"input is not valid UTF-8 ({error.reason})") from error
        cleaned, found = scrub(text)
        data = cleaned.encode("utf-8")
    except Refused as error:
        print(f"error: refused, {error}; nothing was passed through", file=sys.stderr)
        return 2
    except Exception as error:  # fail closed on anything unexpected
        print(f"error: refused, {type(error).__name__}; nothing was passed through", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    print(report_line(found), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
