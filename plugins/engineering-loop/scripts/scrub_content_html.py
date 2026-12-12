"""Hidden HTML elements and the attributes of the tags that stay (scrub_content.py)."""
import html
import re

from scrub_content_clock import CLOCK_STEPS, check_clock, clocked
from scrub_content_md import INLINE_TAG, RECEIVED, inside, markdown_reading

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
