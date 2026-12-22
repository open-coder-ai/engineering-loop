"""Markdown comments, image alt text and unused link definitions (scrub_content.py)."""
import re

from scrub_content_chars import MARK, MARK_TEXT
from scrub_content_clock import CLOCK_STEPS, check_clock, clocked
from scrub_content_inline import BREAK, DEFINITION, LINE_START, markdown_reading
from scrub_content_md import HEADING, LIST_ITEM, block_lines, inside

BRACKET = re.compile(rf"\\.|\[|\]|{BREAK}[ \t]*[\r\n]", re.DOTALL)
BRACKET_RUN = re.compile(r"\[(?:[^\[\]\\]|\\.)*")  # a [ and the text a link label may hold after it
# a footnote definition, after its quote and list markers (one reading of them)
FOOTNOTE = re.compile(r"(?:[ \t]*(?:>|[-+*]|\d{1,9}[.)]))*[ \t]{0,3}\[\^([^\]\s]{1,999})\]:")
FOOTNOTE_USE = re.compile(r"\[\^([^\]\s]{1,999})\](?!:)")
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
    out, position, alts, pairs, literal = [], 0, 0, bracket_pairs(text), markdown_reading(text)[0]
    for found in clocked(re.finditer(r"!\[", text)):
        start = found.start()
        close = pairs.get(start + 1)
        if start < position or close is None:
            continue
        if inside(literal, start) or text[start + 2:close] in ("", MARK, MARK_TEXT):
            continue
        if text[close + 1:close + 2] in ("(", "[") or label(text[start + 2:close]) in labels:
            out += [text[position:start + 2], MARK]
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
            parts.append(text[last:start] + MARK + ending)
            last, count = end, count + 1
    return "".join(parts) + text[last:], count


def drop_footnotes(text):
    """Return (text with each footnote definition nothing refers to replaced by a mark, count): GitHub shows none."""
    if "[^" not in text:
        return text, 0
    literal, lines = markdown_reading(text)[0], block_lines(text)
    used = {label(use.group(1)) for use in clocked(FOOTNOTE_USE.finditer(text)) if not inside(literal, use.start())}
    parts, last, count, position = [], 0, 0, 0
    for index, (offset, line, kind) in enumerate(lines):
        check_clock()
        note = FOOTNOTE.match(line) if kind in ("text", "quote") and index >= position else None
        if note is None or label(note.group(1)) in used:
            continue
        end, blank = index + 1, False
        while end < len(lines):  # its other lines: indented ones, and the rest of its first paragraph
            check_clock()
            following = lines[end][1]
            if not following.strip():
                blank = True
            elif FOOTNOTE.match(following) or blank and not following.startswith(("    ", "\t")):
                break
            end += 1
        while not lines[end - 1][1].strip():
            end -= 1
        stop = lines[end - 1][0] + len(lines[end - 1][1].rstrip("\r\n"))
        parts += [text[last:offset + note.start(1) - 2], MARK]  # the markers before it stay
        last, count, position = stop, count + 1, end
    return "".join(parts) + text[last:], count


def drop_markdown(text, found):
    """Remove markdown comments ([//]: # (x)), unused link definitions and the alt text of images."""
    literal, hits = markdown_reading(text)[0], 0

    def comment_line(match):
        """Return the mark for a markdown comment line, or the line itself where it is code."""
        nonlocal hits
        check_clock()
        if inside(literal, match.start()):
            return match.group()
        hits += 1
        return MARK

    text = COMMENT_LINE.sub(comment_line, text)
    found_lines = definitions(text)
    text, alts = drop_image_alt(text, {name for _, _, name in clocked(found_lines)})
    found_lines = definitions(text) if alts else found_lines
    text, unused = drop_definitions(text, found_lines)
    text, notes = drop_footnotes(text)
    hits += unused + notes
    for kind, count in (("markdown_comment", hits), ("image_alt_text", alts)):
        if count:
            found[kind] = found.get(kind, 0) + count
    return text
