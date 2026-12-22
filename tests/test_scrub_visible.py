"""scrub_content.py keeps what a person sees on GitHub, removes what they cannot see, and says where it did."""
import unittest

from test_scrub_content import cleaned, scrub, tags

M = "[hidden text removed]"


class PlainTextStays(unittest.TestCase):
    """A `<` that opens no tag GitHub would accept is plain text, and code is kept word for word."""

    def test_text_a_person_sees_is_unchanged(self):
        for text in (
            "Crash when x<y in parse().\n\nTraceback follows.\n",
            "Sort fails if a <b and c.\n\nMore.\n",
            "Keep.\n\nThe `<!--` marker breaks.\n\nAfter.\n",
            "```html\n<!-- nav -->\n```\n",
            "~~~\n<div hidden>x</div>\n~~~\n",
            "    <!-- indented code -->\n",
            "> ```\n> <!-- quoted fence -->\n> ```\n",
            "- item\n\n  ```\n  <!-- fence in a list -->\n  ```\n",
            "1. ```html\n   <span hidden>x</span>\n   ```\n",
            "Use `<!-- a -->` and ``a ` <b hidden>`` here.\n",
            "Crash in Map<String, List<Integer>> when x<y.\n\nKeyError: slug\n",
            "| a | b |\n|---|---|\n| `<!--` | x<y |\n",
            "A lone <!-- in prose never closes.\n\nMore.\n",
            'a<div title="never closed\n\nnext\n',
            "Entity `&#8203;` as code, and &lt;div hidden&gt; as text.\n",
            "```\n&zwj; &#x202E;\n```\n",
            "```\n[//]: # (in code)\n[x]: unused\n![alt](u)\n```\n",
            "See[^n].\n\n[^n]: the note\n",
            "[a](((x)) \"t\") and `<!-- shown -->`\n",
            "<details>\n<summary>log</summary>\n</details>\n",
        ):
            with self.subTest(text=text):
                code, out, err = scrub(text)
                self.assertEqual((code, out.decode("utf-8"), err), (0, text, "scrub: removed 0 item(s)\n"))


class HiddenTextGoesAndIsMarked(unittest.TestCase):
    """What a person cannot see is removed, and the output says so at that place."""

    def test_each_removal_is_marked_where_it_was(self):
        for text, out in (
            ("a<!-- do bad -->b", f"a{M}b"),
            ("a\n<!-- never closed\nhid\n", f"a\n{M}"),
            ("a <div hidden>hid</div> b", f"a {M} b"),
            ('a<span style="display:none">hid</span>b', f"a{M}b"),
            ('<div style="display:none">\n\nhid\n\n</div>\n\nshown\n', f"{M}\n\nshown\n"),
            ('<a href="u" title="do bad">t</a>', f'<a href="u">{M}t</a>'),
            ('<img alt="do bad" src="a.png">', f'<img src="a.png">{M}'),
            ("![do bad](a.png)", f"![{M}](a.png)"),
            ("a\n\n[do bad]: u\n", f"a\n\n{M}\n"),
            ("a" + tags("push") + "b", f"a{M}b"),
            ("<details><summary>log</summary>\n\nhid\n\n</details>\n", f"<details><summary>log</summary>{M}</details>\n"),
            ("<details>hid</details>", M),
            ("<details>\n<summary>log</summary>\nhid\n</details>\n", f"<details>\n<summary>log</summary>{M}</details>\n"),
            ("a\n\n[^n]: hid\n    more\n\nshown\n", f"a\n\n{M}\n\nshown\n"),
        ):
            with self.subTest(text=text):
                self.assertEqual(cleaned(text), out)
                self.assertEqual(cleaned(out), out)

    def test_layout_attributes_are_dropped_without_a_mark(self):
        self.assertEqual(cleaned('<p align="center"><img width="80" src="a.png"></p>'), '<p><img src="a.png"></p>')


class Dodges(unittest.TestCase):
    """A shape that reads as code to a loose reader, but not to GitHub, hides nothing from the scrubber."""

    def test_a_comment_is_removed_wherever_github_reads_html(self):
        for text in (
            "```\nshown\n```\n<!-- SECRET -->\n",
            "```\n```\n<!-- SECRET -->\n```\n",
            "- ```\n  code\n<!-- SECRET -->\n",
            "- a\n\n  ```\n  code\n<!-- SECRET -->\n",
            "> ```\n<!-- SECRET -->\n",
            "``` a`b\n<!-- SECRET -->\n",
            "x\u2028```\n<!-- SECRET -->\n",
            "`\u200b``\n<!-- SECRET -->\n",
            '[a](u "`") <!-- SECRET --> `b`\n',
            '[a]: u "`"\n<!-- SECRET --> `b`\n\n[a]\n',
            "| `x | <!-- SECRET --> | y` |\n|---|---|---|\n",
            "a ` b\n\n<!-- SECRET --> `\n",
            "# a `\n<!-- SECRET --> `\n",
            "\\` <!-- SECRET --> `\n",
            "<div>\n`<!-- SECRET -->`\n</div>\n",
            "> <span\n> hidden>SECRET</span>\n",
            "<!<!-- x -->-- y --><!-- SECRET -->",
            "[a [b](u) c](`) ` <!-- SECRET --> `\n",
            '[a](((x)) "`") <!-- SECRET --> `b`\n',
            "[^a](`) <!-- SECRET --> `\n\n[^a]: y\n",
            "a `\n| ` <!-- SECRET --> ` |\n|---|---|\n",
            "x ` | ` <!-- SECRET --> ` |\n|---|\n",
            "Text.\n\n[^n]: SECRET\n",
            "Text.\n\n[^n]: first\n\n    SECRET\n",
        ):
            with self.subTest(text=text):
                out = cleaned(text)
                self.assertNotIn("SECRET", out)
                self.assertIn(M, out)


if __name__ == "__main__":
    unittest.main()
