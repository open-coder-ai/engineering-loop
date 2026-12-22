"""Strip hidden and invisible text from untrusted input (stdin to stdout) and report what was removed.

What a person can see on GitHub stays; what they cannot see is removed, and "[hidden text removed]" stands where
it was. A `<` that opens no tag GitHub would accept is plain text. Code blocks and code spans are kept as written,
but for invisible characters. Invisible characters are counted, and marked only where they can hold words (tag
characters, supplementary variation selectors, a long run). Layout attributes and style values go without a mark.

Known limits: link titles, a code fence's info string, <svg>, <textarea>, <math> and YAML front matter are
left in, and so is text hidden only by rendering. Among those left in:
- a colour that matches the background, or a transparent one: rgba(0,0,0,0), #0000, #ffffff00;
- near-zero values: scale(0.0001), font-size:0.0001px or 1px, opacity:0.001;
- height:0 without overflow:hidden; line-height:0 with it; the screen-reader-only width:1px;height:1px;
  overflow:hidden;
- translateX(-9999px), a negative offset under three digits, filter:opacity(0), clip-path:polygon(...) and an
  inset under 50%;
- a <style> class rule, CSS variables, transform:matrix(...) and a value built with calc(...).
An unclosed hidden element is removed to the end of the text, though a browser may end a <p>, <li> or <span> sooner.
A line ends at CRLF, LF or a lone CR, as Markdown reads them.
An unused link reference definition whose label spans lines, or whose title spans more than MAX_TITLE_LINES lines,
is left in; so is image alt text that a blank line splits (Markdown does not read that as an image either).
Markdown is read by this module's own rules, close to GitHub's and not the same.
A scrub reduces the surface; it does not remove prompt injection.
"""
import argparse
import sys

from scrub_content_chars import *
from scrub_content_chars import drop_characters, drop_entities
from scrub_content_clock import *
from scrub_content_clock import (
    DEADLINE,
    MAX_SECONDS,
    MAX_WALL_SECONDS,
    Refused,
    check_clock,
    cpu_clock,
    wall_clock,
)
from scrub_content_html import *
from scrub_content_html import drop_hidden_blocks
from scrub_content_inline import *
from scrub_content_inline import markdown_reading
from scrub_content_links import *
from scrub_content_links import drop_markdown
from scrub_content_md import *
from scrub_content_md import READINGS

MAX_BYTES = 1 << 20
MAX_PASSES = 50


def scrub(text):
    """Return (cleaned text, counts by kind), repeating every step until nothing more changes."""
    found = {}
    DEADLINE[0] = (cpu_clock() + MAX_SECONDS, wall_clock() + MAX_WALL_SECONDS)
    READINGS.clear()
    text = text[1:] if text.startswith("\ufeff") else text  # Markdown skips a byte order mark
    for _ in range(MAX_PASSES):
        check_clock()
        before = text
        for step in (drop_hidden_blocks, drop_markdown, drop_characters):  # the first two read what GitHub reads
            text = step(text, found)
        text = drop_entities(text, found, markdown_reading(text)[0])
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
