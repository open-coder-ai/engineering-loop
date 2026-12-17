"""Hidden characters, character references and comments (scrub_content.py)."""
import html
import re
import unicodedata
from collections import Counter

from scrub_content_clock import CLOCK_STEPS, check_clock, clocked

BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
ZERO_WIDTH = frozenset(
    "\u00ad\u034f\u115f\u1160\u180e\u200b\u200c\u200d"
    "\u2060\u2061\u2062\u2063\u2064\u3164\ufeff\uffa0"
)
KEPT_CONTROLS = frozenset("\t\n\r")
ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*)(;?)")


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


OPENER = re.compile(r"<!--|<!\[CDATA\[|<![A-Za-z]|<\?[A-Za-z_:]")  # a comment or a declaration, as Markdown reads one


def drop_comments(text, found):
    """Remove HTML comments (an unterminated one to the end) and declarations, CDATA and processing instructions.

    A `<!` or `<?` that opens none of those (`<!\\`, `<? extends`, `a<!b` in a code span) is text and stays; so does a
    declaration with no closing `>`, as Markdown shows it as written. A declaration cannot hold a backtick.
    """
    out, position, close_at, tick = [], 0, {}, -2
    while True:
        check_clock()
        opener = OPENER.search(text, position)
        if opener is None:
            out.append(text[position:])
            return "".join(out)
        start, kind = opener.start(), opener.group(0)
        close = "-->" if kind == "<!--" else "]]>" if kind.endswith("[") else ">"
        if close not in close_at or close_at[close] < start + 2:
            close_at[close] = text.find(close, start + 2)  # the next close at or after here: found once, not per opener
        end = close_at[close]
        if end == -1 and kind != "<!--":
            out.append(text[position:])
            return "".join(out)
        if tick != -1 and tick < start:
            tick = text.find("`", start)  # the next backtick at or after here: found once, not per opener
        if end != -1 and kind != "<!--" and -1 != tick < end:
            out.append(text[position:start + 2])
            position = start + 2
            continue
        out.append(text[position:start])
        found["html_comment"] = found.get("html_comment", 0) + 1
        if end == -1:
            return "".join(out)
        position = end + len(close)
