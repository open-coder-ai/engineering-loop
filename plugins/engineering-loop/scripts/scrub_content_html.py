"""The HTML GitHub reads in a text: comments, hidden elements and tag attributes (scrub_content.py)."""
import html
import re
from operator import itemgetter

from scrub_content_chars import MARK
from scrub_content_clock import CLOCK_STEPS, check_clock, clocked
from scrub_content_inline import html_view, markdown_reading
from scrub_content_md import inside

VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
RAW_HIDDEN = frozenset(("script", "style", "template", "noscript"))
KEPT_ATTRIBUTES = frozenset(("href", "src", "open"))
# layout only: dropped with no mark when the value is one short word or number, so it can hold no sentence
LAYOUT_ATTRIBUTES = frozenset(
    "align valign width height class id dir lang colspan rowspan start rel target size aria-hidden".split())
LAYOUT_VALUE = re.compile(r"[\"']?[A-Za-z0-9_#%.-]{0,24}[\"']?")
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
TAG_BODY = re.compile(r"""(?:[^"'<>]+|"[^"]*(?:"|\Z)|'[^']*(?:'|\Z))*""")


def tag_parts(raw):
    """Return (closing, name, attributes, selfclosing) of a tag written from < to >, or None."""
    body = raw[1:-1]
    closing = body.startswith("/")
    body = body[1:] if closing else body
    selfclosing = body.endswith("/")
    body = body[:-1] if selfclosing else body
    named = re.match(r"[A-Za-z][^\s/]*", body)
    return (closing, named.group(0).lower(), body[named.end():], selfclosing) if named else None


def raw_close(text, close, start, raw):
    """Return where the next `close` GitHub sends as raw HTML starts, at or after start, or -1. One in Markdown's
    own text reaches the browser escaped, or not at all, and closes nothing."""
    found = text.find(close, start)
    while raw is not None and found != -1 and not inside(raw, found):
        check_clock()
        found = text.find(close, found + 1)
    return found


def tokenize(text, start, end, raw=None):
    """Return (start, end, source) of each comment, declaration and tag a browser reads in text[start:end], which is
    part of an HTML block. A comment closes at the first `-->` inside the raw spans (default: any), else it reaches
    the end of the text. A declaration ends at a `>`, which the tags after the block supply at the latest. A tag
    that never closes has no source."""
    found, position, closes, broken = [], start, {}, None
    while True:
        check_clock()
        position = text.find("<", position, end)
        if position == -1:
            return found
        after = text[position + 1:position + 2]
        if text.startswith("<!--", position):
            if "-->" not in closes or -1 != closes["-->"] < position + 2:
                closes["-->"] = raw_close(text, "-->", position + 2, raw)  # found once, not once per opener
            stop = len(text) if closes["-->"] == -1 else closes["-->"] + 3
        elif after in ("!", "?") or after == "/" and not text[position + 2:position + 3].isalpha():
            close = text.find(">", position + 2, end)
            stop = end if close == -1 else close + 1
        elif after.isalpha() or after == "/":
            index = TAG_BODY.match(text, position + 1).end()  # to the first < or > outside a quoted value
            if index >= len(text):  # it takes the openers run into it too: no later pass finds one new
                found.append((position if broken is None else broken, len(text), None))
                return found
            if text[index] == "<":  # no tag: text
                broken, position = position if broken is None else broken, index
                continue
            stop = index + 1
        else:
            position += 1
            continue
        found.append((position, stop, text[position:stop]))
        position, broken = stop, None


def constructs(text):
    """Return (start, end, source) of every comment, declaration and tag GitHub reads in the text, in order."""
    _, html_blocks, found = markdown_reading(text)
    found, covered, view = list(found), 0, html_view(text)
    raw = sorted(html_blocks + [(start, end) for start, end, _ in clocked(found)])
    for start, end in clocked(html_blocks):
        check_clock()
        if end > covered:
            found += tokenize(view, max(start, covered), end, raw)
            covered = max(end, found[-1][1] if found else 0)
    return sorted(found, key=itemgetter(0))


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


def clean_tag(raw, parts, found):
    """Return the tag with every attribute but href, src and open removed, and a mark after it when one of those
    removed could hold text. A tag that loses nothing stays exactly as written."""
    closing, name, attributes, selfclosing = parts
    if closing:
        return raw
    kept, removed, holds_text = [], 0, False
    for count, (attr, value) in enumerate(ATTRIBUTE.findall(attributes), 1):
        if not count % CLOCK_STEPS:  # one tag can hold the whole input
            check_clock()
        if attr.lower() in KEPT_ATTRIBUTES:
            kept.append(f" {attr}={value}" if value else f" {attr}")
        else:
            removed += 1
            holds_text = holds_text or attr.lower() != "style" and bool(value.strip("\"'")) and not (
                attr.lower() in LAYOUT_ATTRIBUTES and LAYOUT_VALUE.fullmatch(value))
    if not removed:
        return raw
    found["html_attribute"] = found.get("html_attribute", 0) + removed
    return f"<{name}{''.join(kept)}{'/' if selfclosing else ''}>" + (MARK if holds_text else "")


def kept_tag(text, tag, found):
    """Return what stands for a tag that stays: the text as written when nothing of the tag is removed."""
    start, stop, raw, parts = tag
    shown = clean_tag(raw, parts, found)
    return text[start:stop] if shown == raw else shown


def element_end(tags, index, name):
    """Return the position in tags of the tag that closes the element opened at index, or len(tags)."""
    depth = 1
    for at in clocked(range(index + 1, len(tags))):
        check_clock()
        parts = tags[at][3]
        if parts and parts[1] == name:  # <div/> opens a div: HTML ignores "/" on a non-void tag
            depth += -1 if parts[0] else 1
            if not depth:
                return at
    return len(tags)


def collapsed(text, tags, index, close, found):
    """Return (what stands for a <details> nobody has opened, how far it reaches): its summary is all that shows."""
    start, stop, raw, parts = tags[index]
    end = tags[close][1] if close < len(tags) else len(text)
    first = index + 1
    if first < close and tags[first][3] and tags[first][3][:2] == (False, "summary"):
        last = element_end(tags, first, "summary")
        if last < close and not text[stop:tags[first][0]].strip():
            hidden = text[tags[last][1]:tags[close][0] if close < len(tags) else len(text)]
            summary, _ = render(text, tags, first, last + 1, stop, tags[last][1], found)
            if hidden.strip() not in ("", MARK):
                found["hidden_block"] = found.get("hidden_block", 0) + 1
                hidden = MARK
            tail = text[tags[close][0]:end] if close < len(tags) else ""
            return kept_tag(text, tags[index], found) + summary + hidden + tail, end
    found["hidden_block"] = found.get("hidden_block", 0) + 1
    return MARK, end


def render(text, tags, index, last, position, end, found):
    """Return (text[position:end] as a reader sees it, the position reached), reading tags[index:last]."""
    out = []
    while index < last:
        check_clock()
        start, stop, raw, parts = tags[index]
        index += 1
        if start < position:
            continue
        out.append(text[position:start])
        position = stop
        if raw is None:
            found["hidden_block"] = found.get("hidden_block", 0) + 1
            out.append(MARK)
        elif parts is None:
            found["html_comment"] = found.get("html_comment", 0) + 1
            out.append(MARK)
        elif parts[0] or not (reason := is_hidden(parts[1], parts[2])):
            out.append(kept_tag(text, tags[index - 1], found))
        else:
            name = parts[1]
            close = index - 1 if name in VOID else element_end(tags, index - 1, name)
            if name == "details" and not is_hidden("", parts[2]):
                shown, position = collapsed(text, tags, index - 1, close, found)
                out.append(shown)
            else:
                found[reason] = found.get(reason, 0) + 1
                out.append(MARK)
                position = tags[close][1] if close < len(tags) else len(text)
    out.append(text[position:end])
    return "".join(out), max(position, end)


def drop_hidden_blocks(text, found):
    """Remove comments and hidden HTML elements with their content, and every attribute but href and src from the
    rest, marking each place."""
    literal = markdown_reading(text)[0]
    tags = [(start, stop, raw, tag_parts(raw) if raw and raw[1:2] not in ("!", "?") else None)
            for start, stop, raw in clocked(constructs(text)) if not inside(literal, start)]
    return render(text, tags, 0, len(tags), 0, len(text), found)[0]
