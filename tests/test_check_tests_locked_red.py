"""Tests for the red-record check of check_tests_locked.py lock (EL-RED)."""
import json
import os
import unittest

from helpers import RepoCase, run_script, write

PLAN = """# Plan 001

## Requirement coverage
| ID | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- |
| R1 | src/export.py | unit: two rows |
| R2 | src/same.py | pin: written against the original code and passing |

## Tasks
### T01: export
- Requirements: R1, R2 · Approach sections: 2.1 · After: none
- Test files: tests/test_export.py, tests/test_import.py, tests/test_pin.py · Interfaces: none
- Risk: normal · Checks: none
"""


class LockNeedsRedRecords(RepoCase):
    """A logged build locks a non-pin test file only after its red run was recorded."""

    def setUp(self):
        """Commit two new test files and a pin test, and start a run log holding one red record of another task."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        write(self.repo, "tests/test_import.py", "assert load() == 1\n")
        write(self.repo, "tests/test_pin.py", "assert same() == 1\n")
        self.tests = self.commit("[001] T01 tests")
        write(self.spec, "plan.md", PLAN)
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T09",
                                    "--test", "tests/test_other.py::test_other", "--output", "FAIL test_other")
        self.assertEqual(code, 0, out + err)

    def lock(self, *args):
        """Run lock for T01 on the tests commit."""
        return run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01",
                          "--commit", self.tests, *args)

    def locked(self):
        """Return the files the lock holds for T01, or none when no lock was written."""
        path = os.path.join(self.spec, "tests-lock.json")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return sorted(json.load(handle)["tasks"]["T01"]["files"])

    def record_all_red(self):
        """Record a red run for the export and import tests."""
        run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                   "--test", "tests/test_export.py::test_export", "--output", "FAIL tests/test_export.py::test_export")
        run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                   "--test", "tests/test_import.py: test_import", "--output", "FAIL: test_import 0 != 1")

    def test_lock_with_every_red_record_present_passes(self):
        self.record_all_red()
        code, out, err = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.locked(), ["tests/test_export.py", "tests/test_import.py", "tests/test_pin.py"])

    def test_lock_with_one_red_record_missing_is_refused_and_names_it(self):
        run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                   "--test", "tests/test_export.py::test_export", "--output", "FAIL tests/test_export.py::test_export")
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", out)
        self.assertIn("- tests/test_import.py", out)
        self.assertNotIn("- tests/test_export.py", out)
        self.assertEqual(self.locked(), [])

    def test_a_pin_test_is_exempt_and_the_output_says_so(self):
        self.record_all_red()
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 0)
        self.assertIn("pin (no red record needed): tests/test_pin.py", out)

    def test_an_unnamed_pin_test_is_not_exempt(self):
        self.record_all_red()
        code, out, _ = self.lock()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_pin.py", out)

    def test_a_red_record_of_another_task_does_not_count(self):
        self.record_all_red()
        code, out, _ = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T02",
                                  "--commit", self.tests)
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)

    def test_a_red_record_of_a_file_with_a_longer_name_does_not_count(self):
        run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                   "--test", "tests/test_export.py::test_export", "--output", "FAIL tests/test_export.py::test_export")
        run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                   "--test", "tests/test_import.py_old: test_import", "--output", "FAIL: test_import 0 != 1")
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_import.py", out)

    def test_a_pin_the_plan_does_not_back_is_refused_and_named(self):
        self.record_all_red()
        write(self.spec, "plan.md", PLAN.replace("pin: written", "unit: written"))
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 1)
        self.assertIn("does not back", out)
        self.assertIn("tests/test_pin.py", out)
        self.assertEqual(self.locked(), [])

    def test_a_pin_missing_from_the_tasks_test_files_is_refused(self):
        self.record_all_red()
        write(self.spec, "plan.md", PLAN.replace(", tests/test_pin.py", ""))
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 1)
        self.assertIn("tests/test_pin.py", out)

    def test_a_pin_of_a_task_with_no_pin_requirement_is_refused(self):
        self.record_all_red()
        write(self.spec, "plan.md", PLAN.replace("Requirements: R1, R2", "Requirements: R1"))
        self.assertEqual(self.lock("--pin", "tests/test_pin.py")[0], 1)

    def test_a_pin_with_no_plan_is_refused(self):
        self.record_all_red()
        os.remove(os.path.join(self.spec, "plan.md"))
        self.assertEqual(self.lock("--pin", "tests/test_pin.py")[0], 1)

    def test_a_pin_backed_by_a_plan_cannot_hide_a_test_that_has_no_red_record(self):
        run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                   "--test", "tests/test_export.py::test_export", "--output", "FAIL tests/test_export.py::test_export")
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_import.py", out)

    def test_pinning_a_file_the_lock_does_not_hold_is_refused(self):
        self.record_all_red()
        code, out, _ = self.lock("--pin", "tests/test_pin.py", "tests/test_typo.py")
        self.assertEqual(code, 1)
        self.assertIn("tests/test_typo.py", out)

    def test_a_spec_folder_with_no_run_log_is_not_checked(self):
        os.remove(os.path.join(self.spec, ".run", "run-log.jsonl"))
        self.assertEqual(self.lock()[0], 0)

    def test_a_full_path_run_whose_log_is_gone_is_refused_in_true_words(self):
        os.remove(os.path.join(self.spec, ".run", "run-log.jsonl"))
        write(self.spec, ".run/progress.md", "# Progress\n- Stage: build\n")
        code, out, _ = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 1, out)
        self.assertIn("have no red record", out)
        self.assertIn("no run log, though progress.md shows a run of the full path", out)
        self.assertEqual(self.locked(), [])
        self.record_all_red()  # the remedy the refusal names makes the log again
        code, out, err = self.lock("--pin", "tests/test_pin.py")
        self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
