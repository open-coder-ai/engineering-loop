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
# a link definition whose target is `#` or `<>` and that carries a title: GitHub shows none of it ([//]: # (x))
LINK_COMMENT = re.compile(r"^(?:[ \t]*(?:>|[-+*]|\d{1,9}[.)]))*[ \t]{0,3}\[[^\]\r\n]*\]:[ \t]*(?:#|<>)"
                          r"[ \t]+(?:\([^\r\n]*\)|\"[^\r\n]*\"|'[^\r\n]*')[ \t]*$", re.M)
OPENER = re.compile(r"(?:^|(?<=[^\\]))(?:\\\\)*(?<!`)(?P<ticks>`+)(?!`)")  # the start of CODE_SPAN: a run of ticks
COMMENT_OPEN = re.compile(rf"{UNESCAPED}<!--")
RUNS = re.compile(r"(?<!`)`+(?!`)")


def spans(text, comments=True):
    """Yield (start, end, is_code, even) for each code span and (when asked) comment, as COMMENT and CODE_SPAN match.

    The same reading in linear time: a code span closes at the next run of ticks of its own length on its line, found
    from a table built once per line, where the regex looked for it again from every opener.
    """
    pos, code, comment, line_end, closers, none, bare = 0, None, None, -1, {}, False, False
    while True:
        if not bare and (code is None or code.start() < pos):
            code = OPENER.search(text, pos)
            bare = code is None  # no opener after here: not looked for again
        if comments and not none and (comment is None or comment.start() < pos):
            comment = COMMENT_OPEN.search(text, pos)
            none = comment is None  # none after here: not looked for again from every opener
        if code is None and not (comments and comment):
            return
        if code is not None and not (comments and comment and comment.start() < code.start()):
            first, last = code.span("ticks")
            if last > line_end:  # a new line: table each run's next run of the same length
                line_end = text.find("\n", last)
                line_end = len(text) if line_end == -1 else line_end
                closers, later = {}, {}
                for run in reversed(list(RUNS.finditer(text, first, line_end))):
                    closers[run.start()] = later.get(run.end() - run.start())
                    later[run.end() - run.start()] = run.end()
            closer = closers.get(first)
            if closer is None:
                pos = last
                continue
            yield code.start(), closer, True, 0
            pos = closer
        else:
            stop = text.find("-->", comment.end())
            stop = len(text) if stop == -1 else stop + 3
            yield comment.start(), stop, False, len(comment.group("even"))
            pos = stop


def mask_comments(text):
    """Return the text with each comment blanked to the line breaks it held (a code span as it is)."""
    out, last = [], 0
    for start, end, is_code, even in spans(text):
        if not is_code:
            out.append(text[last:start] + text[start:start + even] + "\n" * text.count("\n", start, end))
            last = end
    return "".join(out) + text[last:]


def drop_comments(text):
    """Return the text with each comment removed, line breaks and all (a code span as it is); COMMENT.sub, linear."""
    out, last = [], 0
    for start, end, is_code, even in spans(text):
        if not is_code:
            out.append(text[last:start + even])
            last = end
    return "".join(out) + text[last:]


def strip_code(text):
    """Return the text with every code span removed."""
    out, last = [], 0
    for start, end, _, _ in spans(text, comments=False):
        out.append(text[last:start])
        last = end
    return "".join(out) + text[last:]


def has_comment(text):
    """Say whether the text holds a comment outside a code span."""
    return any(not is_code for _, _, is_code, _ in spans(text))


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
    return mask_comments(unfenced(text)[0])


def hiding(text, block=True):
    """Return what in the text a person on GitHub would not see as written: one phrase per kind, in a fixed order.

    block: also code fences and lines indented as code. Comments and tags are read outside code spans and fences.
    """
    kept, markers = unfenced(text)
    found = []
    if has_comment(kept):
        found.append("an HTML comment")
    if any(HTML.search(strip_code(line)) for line in mask_comments(kept).split("\n")):
        found.append("HTML (a tag)")
    if LINK_COMMENT.search(mask_comments(kept)):
        found.append("a Markdown comment")
    if block and any(markers):
        found.append("a code fence")
    if block and any(line.strip() and INDENTED.match(line.expandtabs(4)) for line in text.split("\n")):
        found.append("lines indented as code")
    return found
