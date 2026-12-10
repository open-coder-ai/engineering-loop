"""The build and verify skills give the guard scan command, skip it on no packs and never count an error as clean."""
import os
import re
import unittest

from guard_fixtures import AWS, GitCase
from test_skill_commands import SKILLS, read

COMMAND = re.compile(r'guard_scan\.py" scan --repo (?:\.|\[checkout folder\]) --base \[[^\]]+\] --head HEAD --packs \[ids, comma-separated\]',
                     re.DOTALL)


def step(name, marker):
    """Return the skill's text from the guard scan step to the next numbered step."""
    text = read(os.path.join(SKILLS, name, "SKILL.md"))
    start = text.index(marker)
    return re.split(r"\n\d+[a-z]?\. \*\*", text[start:], maxsplit=1)[0]


class SkillText(unittest.TestCase):
    """What each skill's step says."""

    def test_command_skip_and_error(self):
        """Each step names the exact command, the packs-none skip and the scan error as not clean."""
        for name, marker, repo in (("build", "5a. **Guard scan.**", "."),
                                   ("verify", "5b. **Guard scan.**", "[checkout folder]")):
            text = " ".join(step(name, marker).split())
            self.assertIsNotNone(COMMAND.search(text), name)
            self.assertIn("`Packs: none`", text, name)
            self.assertIn("never a refusal", text, name)
            self.assertIn("never counted as a clean result", text, name)
            self.assertIn(f"--repo {repo}", text, name)


class SeededScan(GitCase):
    """The command each skill gives, run on a seeded diff and on a clean one."""

    def test_one_finding_is_one_blocker_row_and_clean_is_none(self):
        """A diff that adds one credential prints one row for the fix round; a clean diff prints only a none: line."""
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"app.py": f'KEY = "{AWS}"\n'}, "adds a key")
        code, out, _ = self.scan(base, head, "--no-header", packs="loop-basics")
        rows = [line for line in out.splitlines() if line.startswith(("blocking:", "non-blocking:"))]
        self.assertEqual(code, 0, out)
        self.assertEqual(len(rows), 1, out)
        self.assertIn("[secrets/credential-pattern] app.py:1", rows[0])
        clean = self.commit({"notes.txt": "plain text\n"}, "clean")
        code, out, _ = self.scan(head, clean, "--no-header", packs="loop-basics")
        self.assertEqual(code, 0, out)
        self.assertEqual([l for l in out.splitlines() if l.startswith(("blocking:", "non-blocking:"))], [])
        self.assertIn("none:", out)
        self.assertIn("findings: 0 blocking, 0 non-blocking", out)

    def test_a_scan_error_is_exit_2_and_not_clean(self):
        """An unknown pack ends in exit 2 and `guardrails: not run`, never a none: line."""
        base = self.git("rev-parse", "HEAD")
        code, out, _ = self.scan(base, base, packs="no-such-pack")
        self.assertEqual(code, 2)
        self.assertIn("guardrails: not run", out)
        self.assertNotIn("none:", out)


if __name__ == "__main__":
    unittest.main()
