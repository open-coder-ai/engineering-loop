"""A revision handed to check_tests_locked.py is never read by git as an option (git's --end-of-options)."""
import os
import sys
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402


class OptionLikeRevision(RepoCase):
    """Each git call that takes a revision from the caller refuses one that looks like an option."""

    def setUp(self):
        """Commit one test file; name a file an option such as --output would write."""
        super().setUp()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.tests = self.commit("[001] T01 tests: export")
        self.out = os.path.join(os.path.dirname(self.repo), os.path.basename(self.repo) + "-written")
        self.addCleanup(lambda: os.path.exists(self.out) and os.remove(self.out))

    def refused(self, *args):
        """Run the script; it refuses (exit 2) and the option wrote no file."""
        code, out, err = run_script("check_tests_locked.py", *args, "--repo", self.repo)
        self.assertEqual(code, 2, out + err)
        self.assertFalse(os.path.exists(self.out), "git read the revision as --output and wrote a file")
        return err

    def test_check_commit_is_not_an_option(self):
        self.refused("check", "--commit=--output=" + self.out)
        self.refused("check", "--commit=-x")

    def test_check_head_is_not_an_option(self):
        self.refused("check", "--commit", self.tests, "--head=--output=" + self.out)
        self.refused("check", "--commit", self.tests, "--head=-x")

    def test_lock_commit_is_not_an_option(self):
        spec = os.path.join(self.repo, "spec")
        self.refused("lock", spec, "--task", "T01", "--commit=--output=" + self.out)
        self.refused("lock", spec, "--task", "T01", "--commit=-x")

    def test_tree_listing_is_not_an_option(self):
        for revision in ("-x", "--output=" + self.out, "--name-only", "--full-tree"):
            self.assertEqual(check_tests_locked.mode_and_blob_at(self.repo, revision, "tests/test_export.py"),
                             (None, None), revision)
        self.assertFalse(os.path.exists(self.out))

    def test_reached_log_is_not_an_option(self):
        digest = check_tests_locked.digest_at(self.repo, self.tests, "tests/test_export.py")
        files = {"tests/test_export.py": digest}
        self.assertTrue(check_tests_locked.reached(self.repo, self.tests, files))
        for revision in ("-x", "--output=" + self.out, "--all"):
            self.assertFalse(check_tests_locked.reached(self.repo, revision, files), revision)
        self.assertFalse(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
