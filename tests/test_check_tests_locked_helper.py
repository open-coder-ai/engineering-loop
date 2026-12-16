"""Tests for RUN2-B: a test-folder file with no test function is locked by its hash, with no red record."""
import json
import os
import unittest

from helpers import RepoCase, run_script, write

PLAN = """# Plan 001

## Requirement coverage
| ID | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- |
| R1 | src/export.py | unit: two rows |

## Tasks
### T01: export
- Requirements: R1 · Approach sections: 2.1 · After: none
- Test files: tests/test_export.py, tests/e2e/_helpers.py · Interfaces: none
- Risk: normal · Checks: none
"""
HELPER = '"""Shared setup."""\nimport os\n\nROOT = os.getcwd()\n\n\ndef make(name):\n    """Return a path."""\n' \
         '    return os.path.join(ROOT, name)\n\n\nclass Base:\n    def setup(self):\n        self.x = make("a")\n'
TEST = "def test_export():\n    assert export() == 1\n"


class HelperFilesNeedNoRedRecord(RepoCase):
    """A file with no test function is locked by its hash; a file with one still needs its red record."""

    def setUp(self):
        """Start a run log (one red record of another task) and a plan for task T01."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        write(self.spec, "plan.md", PLAN)
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T09",
                                    "--test", "tests/test_other.py::test_other", "--output", "FAIL test_other")
        self.assertEqual(code, 0, out + err)

    def lock(self, files):
        """Commit the files (name: text) and lock them for T01 with no red record; return (code, output)."""
        for name, text in files.items():
            write(self.repo, name, text)
        commit = self.commit("[001] T01 tests")
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01",
                                    "--commit", commit)
        return code, out + err

    def locked(self):
        """Return the files the lock holds for T01, or none when no lock was written."""
        path = os.path.join(self.spec, "tests-lock.json")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return sorted(json.load(handle)["tasks"]["T01"]["files"])

    def test_a_file_with_no_test_function_is_locked_with_no_red_record(self):
        code, out = self.lock({"tests/e2e/_helpers.py": HELPER})
        self.assertEqual(code, 0, out)
        self.assertEqual(self.locked(), ["tests/e2e/_helpers.py"])

    def test_a_file_with_a_test_function_still_needs_its_red_record(self):
        code, out = self.lock({"tests/test_export.py": TEST})
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)
        self.assertEqual(self.locked(), [])

    def test_a_helper_beside_a_test_file_does_not_hide_the_test_file(self):
        code, out = self.lock({"tests/e2e/_helpers.py": HELPER, "tests/test_export.py": TEST})
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)
        self.assertNotIn("- tests/e2e/_helpers.py", out)

    def test_a_test_method_in_a_class_counts_as_a_test(self):
        code, out = self.lock({"tests/e2e/_helpers.py": HELPER + "\n    def test_it(self):\n        pass\n"})
        self.assertEqual(code, 1)
        self.assertIn("- tests/e2e/_helpers.py", out)

    def test_a_module_level_assertion_is_a_test_not_a_helper(self):
        code, out = self.lock({"tests/e2e/_helpers.py": HELPER + "\nassert make('a') == 1\n"})
        self.assertEqual(code, 1)
        self.assertIn("- tests/e2e/_helpers.py", out)

    def test_a_file_that_does_not_parse_is_not_a_helper(self):
        code, out = self.lock({"tests/e2e/_helpers.py": "def broken(:\n"})
        self.assertEqual(code, 1)
        self.assertIn("- tests/e2e/_helpers.py", out)

    def test_a_helper_whose_bytes_changed_after_the_hash_was_taken_is_not_exempt(self):
        write(self.repo, "tests/e2e/_helpers.py", HELPER)
        self.commit("[001] T01 tests")
        write(self.repo, "tests/e2e/_helpers.py", HELPER + "\nassert False\n")
        manifest = os.path.join(self.spec, "manifest.json")
        code, out, err = run_script("check_tests_locked.py", "record", "--repo", self.repo, "--manifest", manifest,
                                    "tests/e2e/_helpers.py")
        self.assertEqual(code, 0, out + err)
        write(self.repo, "tests/e2e/_helpers.py", HELPER)
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01",
                                    "--manifest", manifest)
        self.assertEqual(code, 1, out + err)
        self.assertIn("- tests/e2e/_helpers.py", out)


if __name__ == "__main__":
    unittest.main()
