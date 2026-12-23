"""Design mock checks for check_backlog.py: the scan of a screen's HTML and CSS."""
import os
import re
from html.parser import HTMLParser

import hidden_text


DESIGN_DIR = "design"
MOCK_BARRED = ("script", "iframe", "object", "embed", "base", "link", "frame", "frameset", "applet", "portal",
               "fencedframe")
MOCK_ADDRESS = ("href", "src", "action", "formaction", "data", "poster", "srcset", "ping", "background", "cite",
                "xlink:href", "longdesc", "manifest", "codebase", "usemap", "lowsrc", "dynsrc", "profile", "icon",
                "archive", "classid", "code", "srcdoc")


MOCK_COMMENT = re.compile(r"<!--(?:[^<>!-]|-(?!-))*-->")
MOCK_IMAGE_TAGS = ("img", "source", "input", "image")
MOCK_IMAGE_ATTRS = ("src", "srcset", "href", "xlink:href")


def drop_between(text, opener, closer):
    """Return the text with each opener-to-closer stretch removed, as re.sub(opener.*?closer, flags=DOTALL) did, linear.

    An opener with no closer after it stays, and so does everything after it (the regex tried each later opener and
    failed the same way, from every one of them).
    """
    out, pos = [], 0
    while True:
        start = opener.search(text, pos)
        end = start and closer.search(text, start.end())
        if not end:
            return "".join(out) + text[pos:]
        out.append(text[pos:start.start()])
        pos = end.end()


def design_text(raw, name):
    """Return (the text with its comments dropped, [a finding when a comment is never closed]).

    A comment opened at the start of a line (up to 3 spaces in) hides the rest of the file on GitHub; opened mid-line,
    GitHub still shows what follows, but the check does not read it, and the finding says which.
    """
    text, found = hidden_text.drop_comments(raw), []
    for start, end, is_code, even in hidden_text.spans(raw):
        if not is_code and end == len(raw) and raw[-3:] != "-->":
            at = start + even
            lead = raw[raw.rfind("\n", 0, at) + 1:at]
            hidden = "is hidden and " if len(lead) <= 3 and not lead.strip(" ") else ""
            found.append(f"{name}: a comment is never closed, so everything after it {hidden}is not checked: close it")
    return text, found


def screen_sections(lines):
    """Return [(token, {part name in lower case: its lines})] for each '## S..' section of design.md, in order."""
    found, part = [], None
    for line in lines:
        if re.match(r"^##\s", line):
            head = re.match(r"^##\s+(S[-_.]?\d[\w.-]*?):?(?:\s|$)", line, re.IGNORECASE)
            found.append((head.group(1), {}) if head else None)
            part = None
        elif found and found[-1] is not None:
            sub = re.match(r"^###\s+(.*\S)", line)
            if sub:
                part = sub.group(1).strip().lower()
                found[-1][1].setdefault(part, [])
            elif part:
                found[-1][1][part].append(line)
    return [each for each in found if each]


def css_problems(text):
    """Return what in style text is refused: @import, image-set, expression, a url( that is not #id or an image."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"\\([0-9a-fA-F]{1,6})\s?", lambda each: chr(min(int(each.group(1), 16), 0x10FFFF)), text)
    flat = re.sub(r"\\(.)", r"\1", text, flags=re.DOTALL).lower()
    found = ["imports a stylesheet"] if "@import" in flat else []
    allowed = re.compile(r"url\(\s*[\"']?\s*(?:#|data:image/)")
    if any(not allowed.match(flat[each.start():]) for each in re.finditer(r"url\(", flat)):
        found.append("holds a style address that is not #id or an inline image")
    if re.search(r"image-set\(|image\(|cross-fade\(|expression\(|(?<![\w-])src\(", flat):
        found.append("holds a style function that loads an address")
    return found


class MockScan(HTMLParser):
    """Read a mock with the standard library's HTML parser and note what it must not hold."""

    def __init__(self, siblings):
        super().__init__(convert_charrefs=False)
        self.siblings, self.problems, self.style, self.in_style, self.starts = siblings, [], [], False, 0
        self.foreign = 0

    def note(self, why):
        """Record a problem once."""
        if why not in self.problems:
            self.problems.append(why)

    def address_ok(self, tag, name, value):
        """Say whether an address attribute holds only a #fragment, another mock, or (for an image) an inline image."""
        if re.fullmatch(r"#\S*", value) or value.split("#", 1)[0] in self.siblings:
            return True
        return tag in MOCK_IMAGE_TAGS and name in MOCK_IMAGE_ATTRS and re.fullmatch(
            r"data:image/[a-z0-9.+-]+[;,][^\s\"'<>]*", value, re.IGNORECASE) is not None

    def handle_starttag(self, tag, attrs):
        attrs = [(name.lower(), value or "") for name, value in attrs]
        names = dict(attrs)
        self.starts += tag != "style"
        if tag in MOCK_BARRED:
            self.note(f"holds the element <{tag}>")
        if tag == "meta" and "http-equiv" in names:
            self.note("holds <meta http-equiv>")
        target = names.get("attributename", "").strip().lower()
        if tag in ("set", "animate") and re.match(r"(?:xlink:)?href$|on", target):
            self.note(f"holds <{tag}> that changes an address or a handler")
        for name, value in attrs:
            if name.startswith("on"):
                self.note(f"holds the event-handler attribute {name}")
            if name in MOCK_ADDRESS and not self.address_ok(tag, name, value):
                self.note(f"holds the address {value[:40]!r} in {name}, which is not a #fragment, a mock in "
                          f"{DESIGN_DIR}/ or an inline image")
            if name == "style" or "url(" in value.lower():
                for why in css_problems(value):
                    self.note(why)
        if tag in ("svg", "math"):
            self.foreign += 1
        if tag == "style" and self.foreign:
            self.note("holds <style> inside <svg> or <math>, which browsers read as markup")
        self.in_style = self.in_style or tag == "style"

    def handle_endtag(self, tag):
        self.in_style = self.in_style and tag != "style"
        if tag in ("svg", "math") and self.foreign:
            self.foreign -= 1

    def handle_data(self, data):
        if self.in_style:
            self.style.append(data)
            if "<" in data:
                self.note("holds a < inside <style>, which a browser may read as markup")
        elif re.search(r"<[A-Za-z/!?]", data):
            self.note("holds markup the parser could not read")

    def handle_decl(self, decl):
        if not decl.lower().startswith("doctype"):
            self.note("holds a declaration other than the doctype")

    def handle_pi(self, data):
        self.note("holds a processing instruction")

    def unknown_decl(self, data):
        self.note("holds a declaration the parser could not read")


def to_unclosed_comment(text):
    """Return the text up to its first comment that is never closed. Python before 3.12.11 reads such openers one by
    one, in time that grows with the square of their number. A mock with one is refused all the same (MOCK_COMMENT)."""
    last = max(text.rfind("-->"), text.rfind("--!>"))
    start = text.find("<!--", max(last - 1, 0))  # an opener is closed by a closer from its third character on
    return text if start < 0 else text[:start]


def mock_problems(text, siblings):
    """Return what a mock holds that is refused: a script or frame, an event handler, or an address outside the folder.

    Allowed, never listed refused: an address attribute holds only a #fragment, the file name of a mock in design/, or
    an inline image. A plain-text check with the standard library's parser, not a browser sandbox."""
    scan = MockScan(siblings)
    if any(not MOCK_COMMENT.match(text, each.start()) for each in re.finditer(r"<!--", text)):
        scan.note("holds a comment that browsers and the parser may read differently")
    try:
        scan.feed(to_unclosed_comment(text))
        scan.close()
    except Exception:  # the parser cannot make sense of it: refuse, never pass
        return ["cannot be read as HTML"]
    bare = drop_between(text, re.compile(r"<!--"), re.compile(r"--!?>"))
    bare = drop_between(bare, re.compile(r"<style\b", re.IGNORECASE), re.compile(r"</style\s*>", re.IGNORECASE))
    if len(re.findall(r"<[A-Za-z]", bare)) != scan.starts or "<!--" in bare:
        scan.note("holds markup the parser could not read")
    if re.search(r"<\s*script", text, re.IGNORECASE):
        scan.note("holds the element <script>")
    for why in css_problems("\n".join(scan.style)):
        scan.note(why)
    return scan.problems


def through_link(folder, path):
    """Say whether any part of a relative path under the folder is a symbolic link."""
    parts = path.split("/")
    return any(os.path.islink(os.path.join(folder, *parts[:count])) for count in range(1, len(parts) + 1))
