"""The gate's "cannot check" reasons for a repo git cannot read name the folder, git's reason and the one action."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_gitrepo_known  # noqa: E402
import loop_gate  # noqa: E402


class RemediesWork(unittest.TestCase):
    """The printed action puts the repo right; unreadable or odd names change the words only, never the decision."""

    def setUp(self):
        """A scratch folder, and git told who it is."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        patcher = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b",
                                                "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, folder, *args):
        """Run git in a folder and return its exit code and output."""
        result = subprocess.run(["git", "-c", "protocol.file.allow=always", "-C", folder, *args],
                                capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def path(self, *names):
        """Return a path under the scratch folder."""
        return os.path.join(self.root, *names)

    def test_an_unreadable_git_folder_keeps_the_decision_and_the_generic_text(self):
        repo = self.path("r")
        subprocess.run(["git", "init", "-q", repo], check=True)
        helpers.rmtree(os.path.join(repo, ".git"))
        os.mkdir(os.path.join(repo, ".git"))
        with mock.patch("os.listdir", side_effect=PermissionError("denied")):
            why = loop_gate.stuck_repo(repo)
            self.assertIn("git cannot read the repo at", why)
            loop_gate.known.cache_clear()
            self.assertTrue(loop_gate.known(repo))

    def test_every_format_and_control_character_is_written_out(self):
        for char in ("\u061c", "\u00ad", "\U000e0041", "\u2029", "\u200b"):
            folder = self.path(f"a{char}b")
            subprocess.run(["git", "init", "-q", folder], check=True)
            helpers.rmtree(os.path.join(folder, ".git"))
            os.mkdir(os.path.join(folder, ".git"))
            why = loop_gate.stuck_repo(folder)
            self.assertNotIn(char, why)
            self.assertEqual(why.splitlines(), [why])

    def test_bidi_and_format_controls_are_written_out(self):
        folder = self.path("a\u202eb\u2066c\u200fd")
        subprocess.run(["git", "init", "-q", folder], check=True)
        helpers.rmtree(os.path.join(folder, ".git"))
        os.mkdir(os.path.join(folder, ".git"))
        why = loop_gate.stuck_repo(folder)
        for mark in ("\u202e", "\u2066", "\u200f"):
            self.assertNotIn(mark, why)
        self.assertIn("a\\u202eb\\u2066c\\u200fd", why)

    def test_a_newline_and_escape_in_a_name_or_a_pointer_stay_on_one_line(self):
        # A Windows name holds no newline or escape (a control below 0x20): NEL and DEL stand for them there.
        name, written = ("a\x85b\x7f[31mc", "a\\x85b\\x7f[31mc") if os.name == "nt" else ("a\nb\x1b[31mc", "a\\x0ab\\x1b[31mc")
        folder = self.path(name)
        os.mkdir(folder)
        with open(os.path.join(folder, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: ../gone\nx\x1b[0m\n")
        why = loop_gate.stuck_repo(folder)
        self.assertEqual(why.splitlines(), [why])
        self.assertNotIn("\x1b", why)
        self.assertIn(written, why)
        with mock.patch.dict(os.environ, {"GIT_DIR": self.path("g\nh\x1b")}):
            why = loop_gate.stuck_repo(self.root)
        self.assertEqual(why.splitlines(), [why])
        self.assertIn("g\\x0ah\\x1b", why)

    def test_the_writing_out_is_the_same_for_the_names_a_windows_folder_cannot_have(self):
        self.assertEqual(gate_gitrepo_known.shown("a\nb\x1b[31mc"), "a\\x0ab\\x1b[31mc")
        self.assertEqual(gate_gitrepo_known.shown("g\r\th\x1b"), "g\\x0d\\x09h\\x1b")
        self.assertEqual(gate_gitrepo_known.shown("plain name (1)"), "plain name (1)")  # what is not a control stays as it is


if __name__ == "__main__":
    unittest.main()
