"""Say whether a commit message line credits a model or links an agent session, as GitHub shows the text."""
import html
import re
import unicodedata
import urllib.parse

ATTRIBUTION_RULE = "text/agent-attribution"  # a co-author trailer naming a model, or a link to an agent session
CO_AUTHOR = r"^[\s>*_-]*co-authored-by\s*:(?P<who>.*)$"
VENDOR_NOREPLY = {"noreply@anthropic.com", "noreply@openai.com"}  # exact addresses, compared whole and in lower case
FAMILIES = {"claude", "chatgpt", "gpt", "gemini", "copilot", "codex", "anthropic", "openai"}
TIER_FIRST = {"opus", "sonnet", "haiku", "fable"}
TIERS = TIER_FIRST | {"pro", "ultra", "flash", "nano", "mini", "turbo", "code", "codex", "latest", "preview", "max",
                      "plus", "ai", "agent", "assistant"}
FOLD_LINES = 4  # a trailer's value may continue on at most this many indented lines
AGENT_HOST = r"(?<![\w.@-])(?:https?://)?(?:www\.)?"  # a link may lack its scheme or carry www; not a longer host
SESSION_LINKS = (
    # a chat or share id is a UUID (36 characters); 16 or more keeps /chat/new and the like out
    AGENT_HOST + r"claude\.(?:ai|com)/(?:code/(?:session_|cse_)|session[_/])[\w-]",
    AGENT_HOST + r"claude\.(?:ai|com)/(?:chat|share)[_/][\w-]{16}",
    # a session id without its prefix holds a digit; a page name does not
    AGENT_HOST + r"claude\.(?:ai|com)/code/(?=[\w-]*\d)[\w-]{16,}",
    AGENT_HOST + r"(?:chatgpt\.com|chat\.openai\.com)/(?:share|c)/[\w-]",
)
# markup GitHub does not show as text: these tags (the tag only, not its words), and a backslash before punctuation
KNOWN_TAG = (r"</?(?:a|abbr|b|big|br|cite|code|del|div|em|font|i|ins|kbd|mark|p|q|s|small|span|strong|sub|sup|tt|u)"
             r"\b[^<>]*>")
ESCAPE = r"\\([!-/:-@\[-`{-~])"
INVISIBLE = {"\u115f", "\u1160", "\u3164", "\uffa0"}  # Hangul fillers: letters that draw nothing


def visible(line):
    """Return the line without format characters (zero-width and the like), which would hide a word from the patterns."""
    return line if line.isascii() else "".join(char for char in line if unicodedata.category(char) != "Cf")


def shown(line):
    """Return the line as GitHub shows its text: entities decoded, known tags and escapes dropped, and every
    character that draws nothing (format characters, combining marks, variation selectors) gone."""
    if line.isascii() and "&" not in line and "<" not in line and "\\" not in line:
        return line
    line = "".join(text for _, text in logical([line])) if "<!--" in line else line
    line = re.sub(ESCAPE, r"\1", re.sub(KNOWN_TAG, "", html.unescape(line), flags=re.IGNORECASE))
    return "".join(char for char in line
                   if unicodedata.category(char) not in ("Cf", "Mn", "Me") and char not in INVISIBLE)


def plain(line):
    """Return shown(line) without emphasis marks and percent codes, so a marked-up word reads as the word."""
    line = re.sub(r"(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", re.sub(r"[*`~]", "", shown(line)))
    return urllib.parse.unquote(line) if "%" in line else line


def logical(lines):
    """Return (first line number, text) for each line of the body with its HTML comments cut out, as GitHub shows
    it: a comment that spans lines joins the text around it into the first of them. An unclosed one hides the rest."""
    out, buffer, first, hidden = [], None, 1, False
    for number, line in enumerate(lines, 1):
        at, parts = 0, []
        while True:
            if hidden:
                end = line.find("-->", at)
                if end < 0:
                    break
                at, hidden = end + 3, False
            start = line.find("<!--", at)
            if start < 0:
                parts.append(line[at:])
                break
            parts.append(line[at:start])
            at, hidden = start + 4, True
        if buffer is None:
            buffer, first = "", number
        buffer += "".join(parts)
        if not hidden:
            out.append((first, buffer))
            buffer = None
    if buffer is not None:
        out.append((first, buffer))
    return out


def version_token(token):
    """Say whether a token is digits with at most one trailing letter, such as 5 or 4o."""
    digits = token[:-1] if token[-1:].isalpha() and len(token) > 1 else token
    return digits.isascii() and digits.isdigit()


def model_name(name):
    """Say whether a name is a product or model name: tokens only, no pattern, so the time is linear in its length."""
    for mark in "([":
        name = name.split(mark, 1)[0]
    tokens = re.split(r"[\s.,;:&+/_-]+", name.lower())
    tokens = [token for token in tokens if token and token != "and"]
    if tokens[:1] == ["github"]:
        tokens = tokens[1:]
    if not tokens:
        return False
    if tokens[0] in FAMILIES:
        return all(token in TIERS or token in FAMILIES or version_token(token) for token in tokens[1:])
    return tokens[0] in TIER_FIRST and len(tokens) > 1 and all(version_token(token) for token in tokens[1:])


def named_as_a_model(who):
    """Say whether a trailer's value is a vendor no-reply address, or a name that is a product or a model."""
    who = who.strip()
    start = who.rfind("<")
    if start >= 0 and who.endswith(">"):
        who, address = who[:start], who[start + 1:-1]
        if address.strip().lower() in VENDOR_NOREPLY:
            return True
    return model_name(who.strip().strip("\"'`").strip())


def attribution_hit(line):
    """Say whether a line is a co-author trailer for a model, or holds a link to an agent session; the line as written
    and as GitHub shows it (markup, entities, escapes, hidden characters and percent codes read through) are judged.

    The line may carry its trailer's folded continuation after a newline (see folded); links are read in the first
    line only, as the continuation lines are checked as lines of their own.
    """
    return one_form(line) or (not line.isascii() or any(mark in line for mark in "&<\\*`~_%")) and one_form(plain(line))


def one_form(line):
    """Say whether one form of a line is a co-author trailer for a model, or holds a link to an agent session."""
    line, _, rest = visible(line).partition("\n")
    trailer = re.match(CO_AUTHOR, line, re.IGNORECASE)
    alone = trailer.group("who").strip() if trailer else ""
    joined = " ".join([alone] + rest.split("\n")).strip() if rest else alone
    # the line alone is judged as before; the joined form only adds refusals
    return bool(trailer and (named_as_a_model(alone) or named_as_a_model(joined))) \
        or any(re.search(pattern, line, re.IGNORECASE) for pattern in SESSION_LINKS)


def folded(lines, index):
    """Return the line at index with the indented lines that continue a co-author trailer, joined by newlines."""
    line, end = lines[index], index + 1
    if re.match(CO_AUTHOR, visible(line), re.IGNORECASE):
        while end < len(lines) and end - index <= FOLD_LINES and lines[end][:1] in (" ", "\t") and lines[end].strip():
            end += 1
    return "\n".join(lines[index:end])
