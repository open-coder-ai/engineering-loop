"""The text a pull request publishes holds no link to an agent session and no model credit: at the gate, on both
paths, and in the quick path's ship step."""
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_pr_text  # noqa: E402

# a footer as a client asks for one, made up: the link and the trailer are assembled so no file here holds either
LINK = "https://claude." + "ai/code/" + "session_" + "0123456789ABCDEFGHJKLMNP"
TRAILER = "Co-Authored-" + "By: Claude Opus 4 <noreply@" + "anthropic.com>"
FOOTER = f"## Goal\nAdd a flag.\n\n{LINK}\n"
RULE = "text/agent-attribution"


class PullRequestText(TrustBase):
    """A known repo on a loop branch, judged through the gate's hook."""

    def setUp(self):
        super().setUp()
        self.git("checkout", "-q", "-B", "loop/001-export")

    def test_a_link_in_the_body_file_is_refused_and_its_line_named(self):
        body = write(self.repo, "notes/body.md", FOOTER)
        for command in (f"gh pr create --title t --body-file {body}", "gh pr create --title t -F notes/body.md",
                        f"gh pr edit 3 --body-file={body}", f"gh pr create -t t -F{body}"):
            said = self.bash(command)
            self.assertIn("pull request text line 4", said, command)
            self.assertIn(RULE, said, command)
            self.assertNotIn("0123456789", said, command)

    def test_a_link_or_a_trailer_given_on_the_line_is_refused(self):
        for command in (f"gh pr create --title t --body '{LINK}'", f"gh pr edit 3 -b 'text\n\n{TRAILER}'",
                        f"gh pr create --title '{LINK}' --body ok",
                        f"gh pr create --title t --body-file - <<'EOF'\n{FOOTER}EOF",
                        f"cat > later.md <<'EOF'\n{FOOTER}EOF\ngh pr create --title t --body-file later.md"):
            self.assertIn(RULE, self.bash(command), command)

    def test_text_with_neither_is_not_refused_for_it(self):
        body = write(self.repo, "notes/body.md", "## Goal\nSee https://claude.com/claude-code for the tool.\n")
        for command in (f"gh pr create --title t --body-file {body}", "gh pr create --title t --body plain",
                        "gh pr create --fill", "gh pr edit 3 --title 'a new title'"):
            self.assertNotIn(RULE, self.bash(command), command)


class GitBashPaths(unittest.TestCase):
    def test_on_windows_a_git_bash_drive_path_is_the_file_that_is_read(self):
        """`/c/x` is Git Bash's C:/x: read as written it is no file, and the body went unread."""
        seen = []
        with mock.patch.object(os, "name", "nt"), mock.patch.object(gate_pr_text, "read", seen.append):
            list(gate_pr_text.texts(["--body-file", "/c/work/body.md"], "folder", "gh pr create"))
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].endswith("C:/work/body.md") and "/c/work" not in seen[0], seen)


if __name__ == "__main__":
    unittest.main()
