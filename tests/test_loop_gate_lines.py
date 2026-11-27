"""Tests that the gate reads a command as the shell does: a backslash-newline joins lines before any rule judges it."""
import sys
import unittest

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_lines  # noqa: E402

FORCE = "an agent never forces a push"
CONTINUED = (
    ("git push\\\n -f", FORCE), ("git push \\\n--force", FORCE), ("git push\\\n --delete origin x", FORCE),
    ("git pu\\\nsh -f", FORCE), ("git\\\n push -f", FORCE), ("git push --for\\\nce", FORCE),
    ("git push \\\n  -f \\\n  origin HEAD", FORCE), ("git push origin \\\n +HEAD:x", FORCE),
    ("git push origin \\\n :feature", FORCE), ("git add . && \\\ngit push -f", FORCE),
    ("git -C . \\\n push --force-with-lease", FORCE), ("sh -c 'git push\\\n -f'", FORCE),
    ("git push\\\n origin main", "default branch"), ("git push origin \\\n main", "default branch"),
    ("git commit\\\n --no-verify -m x", "skips git hooks"), ("git commit -m x \\\n --no-verify", "skips git hooks"),
    ("git push \\\n --no-verify origin HEAD", "skips git hooks"),
)
KEPT = (
    "git push \\\n origin \\\n HEAD:refs/heads/x", "git push \\\n -u \\\n origin \\\n HEAD:refs/heads/x",
    "git push \\\n --follow-tags \\\n origin \\\n HEAD:refs/heads/x", "git fetch \\\n origin",
    "echo 'git push\\\n -f' > notes.md", "echo 'a\\\nb'", "echo \"git push \\\n --force\" > notes.md",
    "git commit -m 'git push\\\n -f' --allow-empty", "git commit -m 'x \\\n --no-verify' --allow-empty",
    "git status \\\n --short", "# note\\\ngit status", "echo a\\\\\ngit status",
)


class Lines(base.Blind):
    """A line continuation hides nothing from the gate, and a continued ordinary command stays silent."""

    def test_the_text_is_joined_as_the_shell_joins_it(self):
        join = gate_lines.joined
        self.assertEqual(join("git push\\\n -f"), "git push -f")
        self.assertEqual(join("echo 'a\\\nb'"), "echo 'a\\\nb'")
        self.assertEqual(join('echo "a\\\nb"'), 'echo "ab"')
        self.assertEqual(join("echo a\\\\\nb"), "echo a\\\\\nb")
        self.assertEqual(join("# c\\\nx"), "# c\\\nx")
        self.assertEqual(join("a#b\\\nc"), "a#bc")
        self.assertEqual(join("echo $'a\\'b\\\nc'"), "echo $'a\\'b\\\nc'")
        self.assertEqual(join("echo x\\"), "echo x\\")
        self.assertEqual(join("git status"), "git status")
        self.assertEqual(join("git push\\\n--force"), "git push--force")  # the shell runs a command named push--force

    def test_a_continued_command_is_judged_on_a_loop_branch_a_project_branch_and_the_default_branch(self):
        for place in ([], ["-b", "project/demo", "main"], ["main"]):
            if place:
                self.git("checkout", "-q", *place)
            for command, says in CONTINUED:
                if says == "skips git hooks" and place:
                    continue  # the gate judges hook skips on a loop branch only
                self.assertIn(says, self.hook(command) or "", (place, command))

    def test_a_continued_ordinary_command_is_silent(self):
        for place in ([], ["-b", "project/demo", "main"], ["main"]):
            if place:
                self.git("checkout", "-q", *place)
            for command in KEPT:
                if place == ["main"] and "push" in command and "origin" in command:
                    continue
                self.assertIsNone(self.hook(command), (place, command))

    def test_a_continued_push_is_silent_where_the_loop_does_not_know_the_repo(self):
        for command, _ in CONTINUED:
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)


if __name__ == "__main__":
    unittest.main()
