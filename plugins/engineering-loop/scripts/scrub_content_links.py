"""Markdown comments, image alt text and unused link definitions (scrub_content.py)."""
import re

from scrub_content_clock import CLOCK_STEPS, check_clock, clocked
from scrub_content_md import HEADING, LIST_ITEM, block_lines, inside, markdown_reading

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
BRACKET = re.compile(rf"\\.|\[|\]|{BREAK}[ \t]*[\r\n]", re.DOTALL)
BRACKET_RUN = re.compile(r"\[(?:[^\[\]\\]|\\.)*")  # a [ and the text a link label may hold after it
COMMENT_LINE = re.compile(LINE_START + r"[ \t]{0,3}\[[^\]\r\n]*\]:[ \t]*(?:#|<>)"
                          r"(?:[ \t]+(?:\([^\r\n]*\)|\"[^\r\n]*\"|'[^\r\n]*'))?[ \t]*(?=[\r\n]|\Z)",
                          re.MULTILINE)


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
