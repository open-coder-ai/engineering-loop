"""Every shipped .py parses on the oldest Python the plugin advertises (plugins/engineering-loop/README.md).

ast.parse(feature_version=...) catches grammar gated by version (match, except*, type parameters), but not the f-string
grammar of PEP 701 (Python 3.12): on 3.12 and later it accepts a nested quote, a backslash or a comment inside a
replacement field that 3.11 and earlier refuse. So on 3.12 and later this test also reads each f-string's tokens and
names those three uses; on an older interpreter ast.parse uses that interpreter's own grammar, which is the check.
"""
import ast
import io
import os
import re
import sys
import tokenize
import unittest

from helpers import SCRIPTS

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPTS)))

README = os.path.join(ROOT, "plugins", "engineering-loop", "README.md")
SHIPPED = [os.path.join(ROOT, "plugins")]
FSTRING_TOKENS = sys.version_info >= (3, 12)


def oldest():
    """Return the oldest Python the plugin's README advertises, as (major, minor)."""
    with open(README, encoding="utf-8") as handle:
        found = re.search(r"Python (\d+)\.(\d+) or later", handle.read())
    return int(found.group(1)), int(found.group(2))


def shipped():
    """Return every .py file under the shipped folders, sorted."""
    return sorted(os.path.join(root, name) for top in SHIPPED for root, _, files in os.walk(top)
                  for name in files if name.endswith(".py"))


def closes_early(source, start, end, opening):
    """Say whether an f-string's text, read as Python 3.11 reads it, ends before its own closing quote."""
    quote = opening.lstrip("rRbBfFuU")
    at = start + len(opening)
    while at < end:
        if source[at] == "\\":
            at += 2
            continue
        if source.startswith(quote, at) or (len(quote) == 1 and source[at] == "\n"):
            return at != end - len(quote)
        at += 1
    return False


def pep701_uses(source):
    """Return (line, what) for each f-string use Python 3.11 refuses: a quote that ends it early, a backslash or a
    comment inside a replacement field. Needs Python 3.12 or later, whose tokenizer splits f-strings into tokens."""
    starts = [0]
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))

    def offset(position):
        """Return the offset in source of a (row, column) token position."""
        return starts[position[0] - 1] + position[1]

    found, stack = [], []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        kind = token.type
        if kind == tokenize.FSTRING_START:
            if len(stack) >= 1 and "\\" in token.string:
                found.append((token.start[0], "a backslash inside a replacement field"))
            stack.append(token)
        elif kind == tokenize.FSTRING_END:
            opened = stack.pop()
            if closes_early(source, offset(opened.start), offset(token.end), opened.string):
                found.append((opened.start[0], "a quote inside a replacement field that ends the f-string"))
        elif stack and kind == tokenize.COMMENT:
            found.append((token.start[0], "a comment inside a replacement field"))
        elif stack and "\\" in token.string and (kind != tokenize.FSTRING_MIDDLE or len(stack) > 1):
            found.append((token.start[0], "a backslash inside a replacement field"))
    return found


def problems(path, version):
    """Return what keeps a file from parsing on the given Python version, as 'file:line: what' lines."""
    with open(path, encoding="utf-8") as handle:
        source = handle.read()
    name = os.path.relpath(path, ROOT).replace(os.sep, "/")
    try:
        ast.parse(source, path, feature_version=version)
    except SyntaxError as error:
        return [f"{name}:{error.lineno}: {error.msg}"]
    return [f"{name}:{line}: {what}" for line, what in pep701_uses(source)] if FSTRING_TOKENS else []


class OldestPython(unittest.TestCase):
    """Every shipped .py parses on the oldest advertised Python."""

    def test_the_readme_names_an_oldest_version(self):
        self.assertGreaterEqual(oldest(), (3, 9))

    def test_every_shipped_file_parses_on_the_oldest_advertised_python(self):
        files = shipped()
        self.assertGreater(len(files), 50)
        found = [line for path in files for line in problems(path, oldest())]
        self.assertEqual(found, [], "\n".join(found))


@unittest.skipUnless(FSTRING_TOKENS, "the f-string reader needs Python 3.12 tokens; older Python compiles the files")
class Pep701Reader(unittest.TestCase):
    """The f-string reader names the three uses the review found, and nothing that 3.11 accepts."""

    REFUSED = {"nested quote": "x = f'{d['k']}'\n",
               "nested quote in a call": "def f(item):\n    return f\"{g(f\"{item['a']}\")}\"\n",
               "backslash in a nested string": "x = f\"{re.sub(r'^a:\\s*', '', y)}: \"\n",
               "quote in a raw f-string": "X = rf\"(?:\\\"{T.format('\"')}\\\")\"\n",
               "comment": "x = f'''{a  # note\n}'''\n",
               "backslash in a nested f-string": "x = f\"{f'\\n'}\"\n"}
    ACCEPTED = {"other quote": "x = f\"{d['k']}\"\n", "escape in the text": "x = f\"a\\n{b}\\t\"\n",
                "triple-quoted holds the single quote": "x = f\"\"\"{d[\"k\"]}\"\"\"\n",
                "raw escaped quote": "x = rf\"\\\"{a}\\\"\"\n", "format spec": "x = f\"{a:>{w}}\"\n",
                "doubled braces": "x = f\"{{a}} {b!r}\"\n"}

    def test_each_refused_use_is_named(self):
        for what, source in self.REFUSED.items():
            self.assertTrue(pep701_uses(source), what)

    def test_what_python_3_11_accepts_is_not_named(self):
        for what, source in self.ACCEPTED.items():
            self.assertEqual(pep701_uses(source), [], what)


if __name__ == "__main__":
    unittest.main()
