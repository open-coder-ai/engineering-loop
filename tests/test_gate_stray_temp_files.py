"""W3-31: the refusal for an uncommitted spec folder names a stray temp file and never asks for it to be committed."""
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import GIT_IDENTITY, SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import gate_rules  # noqa: E402

COMMIT = "Commit them"


class StrayTempFiles(unittest.TestCase):
    """A real specs repo whose spec folder holds one committed file."""

    def setUp(self):
        """Make the repo and commit spec.md."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.specs = os.path.realpath(holder.name)
        self.folder = os.path.join(self.specs, "feature")
        self.git("init", "-q", "-b", "main")
        write(self.folder, "spec.md", "a\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "spec")

    def git(self, *args):
        """Run git in the specs repo."""
        subprocess.run(["git", *args], cwd=self.specs, check=True, env={**os.environ, **GIT_IDENTITY},
                       stdout=subprocess.DEVNULL)

    def refusal(self):
        """Return the findings for the spec folder."""
        return gate_rules.rule_specs_recorded({"specs": self.specs}, self.folder)

    def test_an_interrupted_write_is_named_and_not_asked_for_in_a_commit(self):
        write(self.folder, ".write-ab12_x.tmp", "half\n")
        found = self.refusal()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".write-ab12_x.tmp", found[0])
        self.assertNotIn(COMMIT, found[0])

    def test_the_run_log_keeper_s_temp_file_is_named_the_same_way(self):
        write(self.folder, ".tmp-keep-q9z_1", "half\n")
        found = self.refusal()
        self.assertEqual(len(found), 1, found)
        self.assertIn(".tmp-keep-q9z_1", found[0])
        self.assertNotIn(COMMIT, found[0])

    def test_an_ordinary_uncommitted_file_gets_the_message_it_always_did(self):
        write(self.folder, "notes.md", "n\n")
        today = f"specs repo: {self.folder} has changes that are not committed. Commit them in the specs repo."
        self.assertEqual(self.refusal(), [today])

    def test_both_together_keep_the_commit_line_and_name_the_temp_file_apart(self):
        write(self.folder, "notes.md", "n\n")
        write(self.folder, ".write-ab12.tmp", "half\n")
        found = self.refusal()
        self.assertEqual(len(found), 2, found)
        self.assertIn(COMMIT, found[0])
        self.assertNotIn(".write-ab12.tmp", found[0])
        self.assertIn(".write-ab12.tmp", found[1])
        self.assertNotIn(COMMIT, found[1])

    def test_a_temp_shaped_name_with_more_around_it_is_ordinary(self):
        for name in (".write-x.tmp.md", "notes.write-x.tmp", ".write-.tmp", ".tmp-keep-", ".tmp-other-x"):
            with self.subTest(name=name):
                write(self.folder, name, "n\n")
                found = self.refusal()
                self.assertEqual(len(found), 1, found)
                self.assertIn(COMMIT, found[0])
                os.remove(os.path.join(self.folder, name))

    def test_a_tracked_file_of_that_name_that_changed_is_ordinary(self):
        write(self.folder, ".write-ab12.tmp", "one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "oops")
        write(self.folder, ".write-ab12.tmp", "two\n")
        found = self.refusal()
        self.assertEqual(len(found), 1, found)
        self.assertIn(COMMIT, found[0])

    def test_a_clean_folder_is_not_refused_and_a_stray_never_lets_it_pass(self):
        self.assertEqual(self.refusal(), [])
        write(self.folder, ".write-ab12.tmp", "half\n")
        self.assertTrue(self.refusal())

    def test_a_stray_in_a_new_folder_is_still_found(self):
        write(os.path.join(self.folder, "sub"), ".write-ab12.tmp", "half\n")
        found = self.refusal()
        self.assertEqual(len(found), 1, found)
        self.assertIn("sub/.write-ab12.tmp", found[0])


if __name__ == "__main__":
    unittest.main()
