"""Strip hidden and invisible text from untrusted input (stdin to stdout) and report what was removed."""
import argparse
import html
import re
import sys
import unicodedata

MAX_BYTES = 1 << 20
MAX_PASSES = 50
BIDI = frozenset("؜‎‏‪‫‬‭‮⁦⁧⁨⁩")
ZERO_WIDTH = frozenset("­͏ᅟᅠ᠎​‌‍⁠⁡⁢⁣⁤ㅤ﻿ﾠ")
KEPT_CONTROLS = frozenset("\t\n\r")
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
RAW_HIDDEN = frozenset(("script", "style", "template", "noscript"))
KEPT_ATTRIBUTES = frozenset(("href", "src", "open"))
HIDDEN_STYLE = re.compile(
    r"display:none|visibility:(?:hidden|collapse)|font-size:0(?![.\d]*[1-9])|opacity:0(?![.\d]*[1-9])"
    r"|color:transparent|(?:left|top|right|text-indent):-\d{3,}|\\")
ATTRIBUTE = re.compile(r"([^\s\"'<>/=]+)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?")
ENTITY = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*)(;?)")
COMMENT_LINE = re.compile(r"^[ \t]{0,3}\[[^\]\n]*\]:[ \t]*(?:#|<>)(?:[ \t]+(?:\([^\n]*\)|\"[^\n]*\"|'[^\n]*'))?[ \t]*$",
                          re.MULTILINE)
IMAGE_ALT = re.compile(r"!\[([^\]\n]+)\](?=\()")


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
    kept = []
    for char in text:
        kind = char_kind(char)
        if kind:
            found[kind] = found.get(kind, 0) + 1
        else:
            kept.append(char)
    return "".join(kept)


def drop_entities(text, found):
    """Remove character references (&#8203; &zwj;) that stand for a hidden character; others stay."""
    def swap(match):
        """Return an empty string when the reference decodes to hidden characters only."""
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
    out, position = [], 0
    while True:
        start = text.find("<!", position)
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


def tokenize(text):
    """Return the text as ('text', s) and ('tag', closing, name, attributes, selfclosing, raw) pieces."""
    pieces, position, length = [], 0, len(text)
    while position < length:
        start = text.find("<", position)
        while start != -1 and not (start + 1 < length and (text[start + 1].isalpha() or text[start + 1] == "/")):
            start = text.find("<", start + 1)
        if start == -1:
            pieces.append(("text", text[position:]))
            break
        if start > position:
            pieces.append(("text", text[position:start]))
        index, quote = start + 1, ""
        while index < length:
            char = text[index]
            if quote:
                quote = "" if char == quote else quote
            elif char in "\"'":
                quote = char
            elif char in "<>":
                break
            index += 1
        if index >= length or text[index] == "<":
            if index >= length:
                pieces.append(("unterminated", text[start:]))
                break
            pieces.append(("text", text[start:index]))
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


def is_hidden(name, attributes):
    """Return a reason this element is hidden from a reader, else None."""
    if name in RAW_HIDDEN:
        return "hidden_block"
    unopened = name == "details"
    for attr, value in ATTRIBUTE.findall(attributes):
        attr = attr.lower()
        text = html.unescape(value.strip("\"'")).lower()
        if attr == "hidden" or attr == "type" and text == "hidden" and name == "input":
            return "hidden_block"
        if attr == "open":
            unopened = False
        if attr == "style" and HIDDEN_STYLE.search(re.sub(r"/\*.*?\*/|\s+", "", text)):
            return "hidden_block"
    return "hidden_block" if unopened else None


def clean_tag(piece, found):
    """Return the tag with every attribute but href and src removed."""
    _, closing, name, attributes, selfclosing, raw = piece
    if closing:
        return f"</{name}>"
    kept = []
    for attr, value in ATTRIBUTE.findall(attributes):
        if attr.lower() in KEPT_ATTRIBUTES:
            kept.append(f" {attr}={value}" if value else f" {attr}")
        else:
            found["html_attribute"] = found.get("html_attribute", 0) + 1
    result = f"<{name}{''.join(kept)}{'/' if selfclosing else ''}>"
    return raw if result == raw else result


def drop_hidden_blocks(text, found):
    """Remove hidden HTML elements with their content, and every attribute but href and src from the rest."""
    pieces, out, index = tokenize(text), [], 0
    while index < len(pieces):
        piece = pieces[index]
        index += 1
        if piece[0] == "unterminated":
            found["hidden_block"] = found.get("hidden_block", 0) + 1
            break
        if piece[0] == "text":
            out.append(piece[1])
            continue
        if piece[0] == "bogus":
            found["html_comment"] = found.get("html_comment", 0) + 1
            continue
        _, closing, name, attributes, selfclosing, _raw = piece
        reason = None if closing else is_hidden(name, attributes)
        if not reason:
            out.append(clean_tag(piece, found))
            continue
        found[reason] = found.get(reason, 0) + 1
        if name in VOID or selfclosing:
            continue
        depth = 1
        while index < len(pieces) and depth:
            nxt = pieces[index]
            index += 1
            if nxt[0] == "tag" and nxt[2] == name and not nxt[4]:
                depth += -1 if nxt[1] else 1
    return "".join(out)


def drop_markdown(text, found):
    """Remove markdown comments ([//]: # (x)) and the alt text of images."""
    text, hits = COMMENT_LINE.subn("", text)
    text, alts = IMAGE_ALT.subn("![]", text)
    for kind, count in (("markdown_comment", hits), ("image_alt_text", alts)):
        if count:
            found[kind] = found.get(kind, 0) + count
    return text


def scrub(text):
    """Return (cleaned text, counts by kind), repeating every step until nothing more changes."""
    found = {}
    for _ in range(MAX_PASSES):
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
