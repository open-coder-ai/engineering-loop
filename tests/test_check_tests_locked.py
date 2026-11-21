"""Tests for check_tests_locked.py."""
import os
import unittest

from helpers import RepoCase, run_script, write


class TestsLockedByCommit(RepoCase):
    """Small path: the tests commit is the lock."""

    def setUp(self):
        """Commit the tests."""
        super().setUp()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.tests = self.commit("[001] T01 tests: export")

    def locked(self, *extra):
        """Run the check against the tests commit."""
        return run_script("check_tests_locked.py", "check", "--commit", self.tests, "--repo", self.repo, *extra)

    def test_code_written_beside_the_tests_passes(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 0, out)
        self.assertIn("1 file(s) unchanged", out)

    def test_edited_test_fails(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)

    def test_deleted_test_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_export.py"))
        self.assertEqual(self.locked()[0], 1)

    def test_test_edited_in_a_later_commit_fails_with_head(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        head = self.commit("[001] T01: export")
        self.assertEqual(self.locked("--head", head)[0], 1)

    def test_unknown_commit_is_an_input_error(self):
        code, _, _ = run_script("check_tests_locked.py", "check", "--commit", "nope", "--repo", self.repo)
        self.assertEqual(code, 2)


class TestsLockedByManifest(RepoCase):
    """Full path: the tests are handed over uncommitted, so a manifest is the lock."""

    def setUp(self):
        """Hand over one new test file and one edited one, and record them."""
        super().setUp()
        write(self.repo, "tests/test_old.py", "assert old() == 1\n")
        self.commit("existing test")
        write(self.repo, "tests/test_old.py", "assert old() == 2\n")
        write(self.repo, "tests/test_new.py", "assert new() == 1\n")
        self.specs, self.project = self.specs_repo()
        write(self.project, "001-x/.run/handoff/T01/test-notes.md", "notes\n")
        self.manifest = os.path.join(self.project, "001-x/.run/handoff/T01/tests-lock.json")
        self.recorded = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)

    def locked(self):
        """Run the check against the manifest."""
        return run_script("check_tests_locked.py", "check", "--manifest", self.manifest, "--repo", self.repo)

    def test_record_takes_the_handed_over_files(self):
        code, out, _ = self.recorded
        self.assertEqual(code, 0, out)
        self.assertIn("recorded 2 file(s)", out)

    def test_code_written_beside_the_tests_passes(self):
        write(self.repo, "src/new.py", "def new(): return 1\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 0, out)

    def test_edited_new_test_fails(self):
        write(self.repo, "tests/test_new.py", "assert True\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_new.py", out)

    def test_reverted_existing_test_fails(self):
        write(self.repo, "tests/test_old.py", "assert old() == 1\n")
        self.assertEqual(self.locked()[0], 1)

    def test_deleted_test_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_new.py"))
        self.assertEqual(self.locked()[0], 1)

    def test_record_with_nothing_handed_over_is_an_input_error(self):
        self.commit("everything")
        code, _, err = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("no test files", err)

    def test_broken_manifest_is_an_input_error(self):
        write(self.project, "001-x/.run/handoff/T01/tests-lock.json", "[]")
        self.assertEqual(self.locked()[0], 2)


if __name__ == "__main__":
    unittest.main()
