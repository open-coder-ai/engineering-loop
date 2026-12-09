"""`check commit --message-file` refuses a commit message with a model co-author trailer or an agent-session link."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_gate_check_unreadable import gate, git
from test_pr_text_check import (
    ATTRIBUTION,
    CAUGHT,
    FOLDED_CAUGHT,
    FOLDED_PASSING,
    model_trailer,
    session_link,
)

sys.path.insert(0, SCRIPTS)
import loop_gate

HUMAN = "Co-Authored" + "-By: Ada Lovelace <ada@example.org>"


class CommitAttribution(unittest.TestCase):
    """The gate by hand on a repository off any loop branch, with the message in a file."""

    def setUp(self):
        """Make a repository with one commit and a folder for message files."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = os.path.join(self.root, "r")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "x")

    def check(self, message, name="msg.txt"):
        """Write the message (text or bytes) to a file and return the gate's result on it."""
        path = os.path.join(self.root, name)
        with open(path, "wb") as handle:
            handle.write(message if isinstance(message, bytes) else message.encode("utf-8"))
        return gate(self.repo, "commit", "--message-file", path)

    def test_a_model_co_author_trailer_is_refused_by_line_and_rule_never_by_its_text(self):
        done = self.check(f"Fix the parser\n\nBody text.\n\n{model_trailer()}\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"commit message line 5: {ATTRIBUTION}", done.stdout)
        self.assertNotIn("noreply", done.stdout)
        self.assertNotIn("Son" + "net", done.stdout)

    def test_a_human_co_author_trailer_passes(self):
        done = self.check(f"Fix the parser\n\n{HUMAN}\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_session_link_is_refused_by_line_and_rule_never_by_its_text(self):
        done = self.check(f"Fix the parser\n\nSee {session_link()}\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"commit message line 3: {ATTRIBUTION}", done.stdout)
        self.assertNotIn("session_", done.stdout)

    def test_a_link_to_the_product_home_page_or_docs_passes(self):
        links = ("https://" + "claude" + ".ai", "https://" + "claude" + ".com/docs", "https://code.claude.com/docs")
        for link in links:
            done = self.check(f"Fix the parser\n\nSee {link} for the docs.\n")
            self.assertEqual(done.returncode, 0, f"{link}: {done.stdout}{done.stderr}")

    def test_the_word_model_in_prose_passes(self):
        done = self.check("Fix the model loader\n\nThe model co-author field is read as a string.\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_every_form_the_pull_request_check_catches_is_refused_here(self):
        for form in CAUGHT:
            done = self.check(f"Subject\n\n{form}\n")
            self.assertEqual(done.returncode, 1, f"{form!r}: {done.stdout}{done.stderr}")

    def test_the_matcher_is_the_pull_request_checks_own(self):
        import pr_text_check
        with mock.patch.object(pr_text_check, "attribution_hit", return_value=True) as matcher:
            self.assertEqual(len(loop_gate.rule_commit_attribution("one\ntwo")), 2)
        self.assertEqual(matcher.call_count, 2)

    def test_a_missing_message_file_is_not_checked_and_does_not_crash(self):
        done = gate(self.repo, "commit", "--message-file", os.path.join(self.root, "absent.txt"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def could_not_check(self, done, name):
        """Assert exit 2 with one error line and no traceback."""
        self.assertEqual(done.returncode, 2, f"{name}: {done.stdout}{done.stderr}")
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, f"{name}: {done.stderr!r}")
        self.assertTrue(done.stderr.startswith("error:"), done.stderr)

    def test_a_message_that_is_not_utf8_is_could_not_check_never_a_pass(self):
        bad = b"Fix \xff\xfe the parser\n\n"
        self.could_not_check(self.check(bad + HUMAN.encode() + b"\n"), "invalid bytes")
        self.could_not_check(self.check(bad + model_trailer().encode() + b"\n", "bad2.txt"), "invalid bytes, trailer")

    def test_a_utf16_message_is_could_not_check_never_a_pass(self):
        text = f"Fix the parser\n\n{model_trailer()}\n"
        self.could_not_check(self.check(text.encode("utf-16"), "u16.txt"), "utf-16 with BOM")

    def test_a_bom_before_a_model_trailer_is_still_refused_and_before_a_human_one_passes(self):
        bom = b"\xef\xbb\xbf"
        done = self.check(bom + f"{model_trailer()}\n".encode(), "bom1.txt")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"commit message line 1: {ATTRIBUTION}", done.stdout)
        done = self.check(bom + f"{HUMAN}\n".encode(), "bom2.txt")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_trailer_folded_over_lines_is_judged_as_one_line_and_named_by_its_first_line(self):
        for form in FOLDED_CAUGHT:
            done = self.check(f"Subject\n\n{form}\n")
            self.assertEqual(done.returncode, 1, f"{form!r}: {done.stdout}{done.stderr}")
            self.assertIn(f"commit message line 3: {ATTRIBUTION}", done.stdout)

    def test_a_folded_human_trailer_or_an_unfolded_next_line_passes(self):
        for form in FOLDED_PASSING:
            done = self.check(f"Subject\n\n{form}\n")
            self.assertEqual(done.returncode, 0, f"{form!r}: {done.stdout}{done.stderr}")

    def test_a_latin1_message_is_still_could_not_check(self):
        done = self.check("Caf\xe9 fix\n\n".encode("latin-1") + HUMAN.encode() + b"\n", "latin1.txt")
        self.could_not_check(done, "latin-1")

    def test_a_directory_as_the_message_file_does_not_crash(self):
        done = gate(self.repo, "commit", "--message-file", self.root)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn(done.returncode, (0, 2))

    def test_other_events_do_not_read_the_message(self):
        script = os.path.join(SCRIPTS, "loop_gate.py")
        done = subprocess.run([sys.executable, script, "check", "push", "--repo", self.repo],
                              capture_output=True, text=True, check=False)
        self.assertNotIn("agent-attribution", done.stdout)


if __name__ == "__main__":
    unittest.main()
