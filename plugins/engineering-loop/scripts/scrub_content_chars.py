"""Hidden characters, character references and comments (scrub_content.py)."""
import html
import re
import unicodedata
from collections import Counter

from scrub_content_clock import CLOCK_STEPS, check_clock, clocked
from scrub_content_md import inside

BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
ZERO_WIDTH = frozenset(
    "\u00ad\u034f\u115f\u1160\u180e\u200b\u200c\u200d"
    "\u2060\u2061\u2062\u2063\u2064\u3164\ufeff\uffa0"
)
KEPT_CONTROLS = frozenset("\t\n\r")
MARK_TEXT = "hidden text removed"
MARK = f"[{MARK_TEXT}]"  # written where something that holds text was removed
LONG_RUN = 8  # this many invisible characters together can spell out text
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


def carries_text(run):
    """Say whether a run of invisible characters can hold words: tag characters, supplementary variation selectors,
    or a long run."""
    return len(run) >= LONG_RUN or any(0xE0000 <= ord(char) <= 0xE007F or 0xE0100 <= ord(char) <= 0xE01EF
                                       for char in run)


def drop_characters(text, found):
    """Remove every hidden character from the text, counting each by kind; mark a run that can hold text."""
    hidden = []
    for char, count in clocked(Counter(text).items()):
        kind = char_kind(char)
        if kind:
            found[kind] = found.get(kind, 0) + count
            hidden.append(f"\\U{ord(char):08x}")
    if not hidden:
        return text

    def swap(match):
        """Return what stands where the run was."""
        check_clock()
        return MARK if carries_text(match.group()) else ""
    return re.sub(f"[{''.join(hidden)}]+", swap, text)


def drop_entities(text, found, literal=()):
    """Remove character references (&#8203; &zwj;) that stand for a hidden character; others stay, as does one
    inside a literal (code) span, which shows as written."""
    calls = [0]

    def swap(match):
        """Return what stands where a reference that decodes to hidden characters only was."""
        if not calls[0] % CLOCK_STEPS:
            check_clock()
        calls[0] += 1
        name, semicolon = match.groups()
        if not semicolon and not name.startswith("#") or inside(literal, match.start()):
            return match.group(0)
        decoded = html.unescape(match.group(0))
        if decoded == match.group(0):
            return decoded
        if name.startswith("#") and decoded == "\ufffd" or decoded and all(char_kind(char) for char in decoded):
            found["hidden_entity"] = found.get("hidden_entity", 0) + 1
            return MARK if carries_text(decoded) else ""
        return match.group(0)
    return ENTITY.sub(swap, text)
