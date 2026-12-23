"""Seven review lines of the infra, dependencies and security packs stand where they should and stay short."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKS = os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "checks")
WORD_CAP = 35

LINES = {
    "infra": (
        "- Flag: a stranger's text (title, body, branch) in `${{ }}` inside `run:`; via `env:`, quoted, passes.",
        ("- Flag: `pull_request_target` or `workflow_run` with secrets or write access running a stranger's code "
         "or files; reading them as data passes."),
    ),
    "dependencies": (
        ("- Flag: a private package a public registry could answer (`--extra-index-url`; an unowned scope with no "
         "registry); a sole private index passes."),
    ),
    "security": (
        ("- Flag: a server fetch of an outside URL that can reach internal addresses, even by redirect; an "
         "allowlist without redirects passes."),
        ("- Flag: money, stock, limits or one-time codes checked, then changed separately; one atomic update or "
         "lock passes."),
        ("- Flag: request fields copied in that the caller must not set (price, role, owner, status); an "
         "allowed-field list passes."),
        ("- Flag: a token choosing its algorithm, key source or issuer; an upload trusted by name or "
         "`Content-Type` alone."),
    ),
}


def read(name):
    """Return the text of a check pack."""
    with open(os.path.join(PACKS, name + ".md"), encoding="utf-8") as handle:
        return handle.read()


class CheckGapLines(unittest.TestCase):
    """Each line is one bullet of its pack's Review section, under the word cap, with its sources dated above."""

    def test_each_line_stands_once_in_the_review_section_of_its_pack(self):
        for name, lines in LINES.items():
            text = read(name)
            review = text.split("\n## Review\n", 1)[1].split("\n## ", 1)[0].splitlines()
            for line in lines:
                self.assertIn(line, review, name)
                self.assertEqual(text.count(line), 1, name)

    def test_each_line_is_at_most_thirty_five_words(self):
        for name, lines in LINES.items():
            for line in lines:
                self.assertLessEqual(len(line[len("- "):].split()), WORD_CAP, f"{name}: {line}")

    def test_each_pack_names_its_sources_and_the_day_they_were_read(self):
        for name in LINES:
            head = read(name).split("\n## ", 1)[0]
            self.assertRegex(head, re.compile(r"^Sources?, read \d{4}-\d{2}-\d{2}: \S", re.MULTILINE), name)


if __name__ == "__main__":
    unittest.main()
