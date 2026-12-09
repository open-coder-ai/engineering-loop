"""Tests that each listed agent file has a `## Red flags` section of at most five well-formed lines."""
import os
import re
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
FILES = [
    "build/agents/implementer-agent.md", "build/agents/builder-agent.md", "build/agents/test-author-agent.md",
    "build/agents/reviewer-agent.md", "build/agents/security-reviewer-agent.md",
    "verify/agents/verifier-agent.md", "plan/agents/planner-agent.md",
]
EMPTY = "No line yet: none has a recorded source."
EMPTY_FILES = {  # only these may carry the empty form: no recorded source yet for a line in them
    "build/agents/security-reviewer-agent.md", "plan/agents/planner-agent.md", "build/agents/test-author-agent.md",
}
MAX_LINES = 5
RETURN = re.compile(r"[A-Z]{2,}(?: [A-Z]{2,})*|`[^`]+`|\b\w+:")


def split_file(rel):
    """Return (text outside the Red flags section, the section's lines or None when it is missing)."""
    with open(os.path.join(SKILLS, rel), encoding="utf-8") as f:
        text = f.read()
    parts = re.split(r"^## Red flags[ \t]*\n", text, maxsplit=1, flags=re.M)
    if len(parts) == 1:
        return text, None
    body, _, rest = parts[1].partition("\n## ")
    return parts[0] + rest, [ln for ln in body.splitlines() if ln.strip()]


class RedFlags(unittest.TestCase):
    def test_each_file_has_the_section_after_you_must_not(self):
        for rel in FILES:
            with self.subTest(rel):
                with open(os.path.join(SKILLS, rel), encoding="utf-8") as f:
                    heads = re.findall(r"^## (.+?)\s*$", f.read(), flags=re.M)
                self.assertIn("Red flags", heads, rel + " has no `## Red flags` section")
                self.assertEqual(heads.index("Red flags"), heads.index("You must not") + 1,
                                 rel + ": the section goes right after `## You must not`")

    def test_at_most_five_lines(self):
        for rel in FILES:
            with self.subTest(rel):
                lines = split_file(rel)[1]
                self.assertIsNotNone(lines, rel)
                self.assertLessEqual(len(lines), MAX_LINES)

    def test_each_line_has_the_three_parts(self):
        for rel in FILES:
            lines = split_file(rel)[1] or []
            if lines == [EMPTY] and rel in EMPTY_FILES:
                continue
            for ln in lines:
                with self.subTest(rel, line=ln):
                    parts = ln.split(" → ")
                    self.assertEqual(len(parts), 3, "want: \"thought\" → rule → return")
                    self.assertRegex(parts[0], r'^"[^"]+"$', "the thought is one quoted phrase")
                    self.assertTrue(parts[1].strip() and parts[2].strip())

    def test_each_line_names_a_return_or_rule_the_file_states(self):
        for rel in FILES:
            outside, lines = split_file(rel)
            for ln in lines or []:
                if ln == EMPTY and rel in EMPTY_FILES:
                    continue
                with self.subTest(rel, line=ln):
                    tokens = RETURN.findall(ln.split(" → ")[-1])
                    self.assertTrue(tokens, "the last part names no return (a marker, a `command` or a `field:`)")
                    for tok in tokens:
                        self.assertIn(tok.strip("`"), outside, tok + " is not stated elsewhere in the file")

    def test_no_persona_or_tone_words(self):
        for rel in FILES:
            with self.subTest(rel):
                for ln in split_file(rel)[1] or []:
                    self.assertNotRegex(ln.lower(), r"you are |careful|please|always remember|\bmust\b")


if __name__ == "__main__":
    unittest.main()
