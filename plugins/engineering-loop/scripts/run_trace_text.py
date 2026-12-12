"""Clean text for printing: hidden characters, ANSI sequences and secrets removed (run_trace's helpers)."""
import functools
import json
import re

import scrub_content
from guard_checks.base import compiled, data

VIEW = 800  # characters of a result looked at for what is printed of it
KEEP = 2000  # characters of a text looked at before it is cut
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")
ODD = re.compile(r"[^\x20-\x7e\n\t]|[<&]")  # a text with none of these is left as scrub_content would leave it
ANSI = re.compile(  # ECMA-48: strings (DCS, SOS, PM, APC, OSC), CSI, ESC + intermediates + final, a few single finals
    r"\x1b[PX^_].*?(?:\x1b\\|\x07|\Z)|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-?]*[ -/]*[@-~]|\x9b[0-?]*[ -/]*[@-~]"
    r"|\x1b[ -/]+[0-~]|\x1b[0-~]|\x1b", re.DOTALL)
WITHHELD = "[secret removed; rest withheld]"
_SECRETS = []


def plain(text, keep=KEEP):
    """Return the text with ANSI sequences and hidden characters removed, or None when scrub refuses it."""
    cut = ANSI.sub("", text[:2 * keep])[:keep]
    if len(text) > keep and cut[-1:].strip():  # a word that runs past the cut may start a secret too long to match
        cut = cut.rsplit(None, 1)[0] if len(cut.split()) > 1 else ""
    if ODD.search(cut):  # hidden characters go first: one inside a token would hide it from the patterns
        try:
            cut = scrub_content.scrub(cut)[0]
        except scrub_content.Refused:
            return None
    return CONTROL.sub(" ", cut)


def view(text):
    """Return the part of a tool result that can be printed: from its first non-empty line, up to 3 non-empty lines and
    VIEW characters. A word that the cut runs through is dropped, so a token is never half printed."""
    start = len(text) - len(text.lstrip())
    end, seen = start, 0
    for found in re.finditer(r"[^\n]+", text[start:start + VIEW]):
        if found.group(0).strip():
            seen += 1
        end = start + found.end()
        if seen == 3:
            break
    piece = text[start:end]
    if end < len(text) and text[end:end + 1].strip() and piece[-1:].strip():
        piece = piece.rsplit(None, 1)[0] if len(piece.split()) > 1 else ""
    return piece


def analyse(content):
    """Return (first shown line, shown lines, plain lines, whether a secret was withheld) for a tool result's text.

    The secret rule runs on what can be printed (see view) before any cut by lines; the plain lines are the whole
    result, unredacted, for the labels only. A short result is analysed once and remembered.
    """
    return remembered(content) if len(content) <= 1024 else examined(content)


@functools.lru_cache(maxsize=4096)
def remembered(content):
    """Return examined(content), remembered for a repeated short result."""
    return examined(content)


def examined(content):
    """Return analyse(content), unremembered."""
    marked = withhold(plain(view(content)) or "")
    shown = [row for row in marked.splitlines() if row.strip()]
    lines = [row for row in (plain(content, 16 * KEEP) or "").splitlines() if row.strip()]
    return (shown[0] if shown else ""), shown, lines, WITHHELD in marked


def withhold(text):
    """Return the text up to the first secret-pattern match, then the marker (all of it when nothing matches)."""
    if not _SECRETS:
        _SECRETS.extend((re.compile(data("secret_patterns.json")["prefilter"]), compiled("secret_patterns.json")))
    found = _SECRETS[1].search(text) if _SECRETS[0].search(text) else None
    return text[:found.start()] + WITHHELD if found else text


def clean(text, limit):
    """Return the cleaned first `limit` characters of a text; a short text is cleaned once and remembered."""
    return cached(text, limit) if len(text) <= 512 else cleaned(text, limit)


@functools.lru_cache(maxsize=8192)
def cached(text, limit):
    """Return cleaned(text, limit), remembered for a repeated short text (a tool name, a repeated message)."""
    return cleaned(text, limit)


def cleaned(text, limit):
    """Return the first `limit` characters of a text on one line, with hidden text and secrets removed.

    The whole field is cleaned and searched at once. At the first secret-pattern match the text before it is printed,
    then a marker, and nothing more of the field: the cost is that the tail of a field holding a secret is not shown.
    """
    cut = plain(text)
    if cut is None:
        return "[text not shown: scrub refused it]"
    return " ".join(withhold(cut).split())[:limit]


def full_text(value):
    """Return a tool result's text (a string, or the text parts of a list) joined with newlines."""
    if isinstance(value, list):
        value = "\n".join(part.get("text", "") for part in value if isinstance(part, dict)
                          and isinstance(part.get("text"), str))
    return value[:16 * KEEP] if isinstance(value, str) else ""


def stripped(value, depth=0, budget=None):
    """Return a copy of a JSON value with each string cleaned (secrets withheld), before it is dumped as JSON.

    Every node, a dict key included, counts against one budget; past it the rest is withheld, not cleaned.
    """
    budget = [200] if budget is None else budget
    budget[0] -= 1
    if budget[0] < 0 or depth > 6:
        return "..."
    if isinstance(value, str):
        return clean(value, KEEP)
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            budget[0] -= 1
            if budget[0] < 0:
                out["..."] = "..."
                break
            out[clean(str(key), 80)] = stripped(item, depth + 1, budget)
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            if budget[0] < 0:
                out.append("...")
                break
            out.append(stripped(item, depth + 1, budget))
        return out
    return value


def argument(name, tool_input):
    """Return the command or path a tool call is about, as one string."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "file_path", "path", "pattern", "url", "query", "prompt", "description", "skill"):
        if isinstance(tool_input.get(key), str):
            return tool_input[key]
    return json.dumps(stripped(tool_input), sort_keys=True, ensure_ascii=False)[:KEEP]
