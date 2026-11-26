"""Tests that every skill and agent file's frontmatter is valid for a strict YAML reader."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIELD = re.compile(r"^([A-Za-z][\w-]*):[ \t]+(.*?)\s*$")


def frontmatter_lines(text):
    """Return the lines of a file's leading --- block, or None when it has none."""
    found = re.match(r"---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    return found.group(1).splitlines() if found else None


def bad_values(text):
    """Return each `key: value` line whose value holds a `: ` or ` #` and is not in quotes, which YAML rejects."""
    bad = []
    for line in frontmatter_lines(text) or []:
        field = FIELD.match(line)
        if not field or field.group(2)[:1] in ('"', "'", "[", "{", "|", ">"):
            continue
        if ": " in field.group(2) or " #" in field.group(2) or field.group(2).endswith(":"):
            bad.append(line)
    return bad


class Frontmatter(unittest.TestCase):
    """The block between the first two --- lines reads as YAML."""

    def test_the_checker_flags_an_unquoted_colon_and_passes_quoted_and_plain_values(self):
        self.assertEqual(bad_values("---\nname: a\ndescription: Does x: then y\n---\nbody\n"), ["description: Does x: then y"])
        for ok in ('description: "Does x: then y"', "description: 'a: b'", "description: plain words, with commas",
                   "argument-hint: [spec number]", "tools: Read, Grep", "description: a:b", "description: >\n  a: b"):
            self.assertEqual(bad_values(f"---\nname: a\n{ok}\n---\n"), [], ok)

    def test_every_skill_and_agent_file_under_plugins_has_valid_frontmatter(self):
        names = sorted(glob.glob(os.path.join(ROOT, "plugins", "**", "*.md"), recursive=True))
        checked = 0
        for name in names:
            with open(name, encoding="utf-8") as handle:
                text = handle.read()
            if frontmatter_lines(text) is None:
                continue
            checked += 1
            self.assertEqual(bad_values(text), [], os.path.relpath(name, ROOT))
        self.assertGreater(checked, 20)


if __name__ == "__main__":
    unittest.main()
