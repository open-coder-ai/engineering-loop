"""A record whose own Commands table shows a failing run is no pass: `check pr` refuses it, the summary says so."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
from collect_run_summary_ci import verdict_line
from verify_record_stale import failures, not_all_pass
from verify_record_table import keep_baseline

SUITE = "python3 -m unittest discover -s tests"
ROW = "| R1 | - | tests/test_export.py: header | 1 passed | src/export.py | pass | |"


def record(*commands):
    """Return a record with these Commands rows, as (command, result, notes), and one requirement that passes."""
    table = "".join(f"| {command} | {result} | {notes} |\n" for command, result, notes in commands)
    return ("# Verify export\n\n## Commands run (real output)\n"
            "| Command | Result | Notes |\n| --- | --- | --- |\n" + table + "\n## Every requirement\n"
            "| ID | Spec | Tests | Ran | Code | Result | Reason |\n| --- | --- | --- | --- | --- | --- | --- |\n"
            + ROW + "\n")


class Counts(unittest.TestCase):
    """What a result cell says failed."""

    def test_green_results_state_no_failure(self):
        for text in ("13 passed", "12 passed, 1 xfailed", "Ran 6 tests in 0.004s OK", "OK (expected failures=1)",
                     "3 passed, 0 failed, 2 skipped", "tests run: 4, failures: 0, errors: 0", "exit 0",
                     "no errors", "clean", "12 passed; the error cases too", "test result: ok. 3 passed; 0 failed"):
            with self.subTest(text):
                self.assertEqual(failures(text), 0)

    def test_red_results_state_one(self):
        for text, count in (("12 passed, 1 failed", 1), ("FAILED (failures=2)", 2), ("Ran 6 tests FAILED", 1),
                            ("Tests: 3 failed, 9 passed", 3), ("BUILD FAILED", 1), ("exit 1", 1),
                            ("2 errors", 2), ("Ran 6 tests in 0.1s FAILED (failures=1, errors=1)", 2), ("failed", 1), ("timed out", 1), ("# fail 4", 4)):
            with self.subTest(text):
                self.assertEqual(failures(text), count)


class Record(unittest.TestCase):
    """The record's table, and the two answers to a red row: a later green run, or a test red before the build."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec = folder.name

    def judged(self, *commands, merge=False):
        """Return the findings on a record with these Commands rows."""
        write(self.spec, "verify.md", record(*commands))
        return not_all_pass(self.spec, cannot_tell=not merge)

    def test_a_red_suite_in_the_commands_table_is_no_pass(self):
        for merge in (False, True):
            found = self.judged((SUITE, "12 passed, 1 failed", "test_missing_file_exits_1 fails"), merge=merge)
            self.assertEqual(len(found), 1)
            self.assertIn("A red run is no pass", found[0])
        self.assertIn("- Verify: not passed", verdict_line(self.spec, self.spec))

    def test_a_red_run_before_the_fix_and_a_green_one_after_passes(self):
        self.assertEqual(self.judged((SUITE, "12 passed, 1 failed", "before the fix"),
                                     (f"`{SUITE}` (after the fix)", "13 passed", "")), [])
        self.assertIn("- Verify: pass", verdict_line(self.spec, self.spec))

    def test_a_green_run_followed_by_a_red_one_is_no_pass(self):
        self.assertEqual(len(self.judged((SUITE, "13 passed", ""), (SUITE, "12 passed, 1 failed", ""))), 1)

    def test_another_commands_green_run_answers_nothing(self):
        self.assertEqual(len(self.judged((SUITE, "12 passed, 1 failed", ""), ("ruff check .", "clean", ""))), 1)

    def test_one_xfailed_passes(self):
        self.assertEqual(self.judged((SUITE, "12 passed, 1 xfailed", "")), [])

    def test_the_verifiers_broken_copy_and_a_required_failure_pass(self):
        self.assertEqual(self.judged(
            ("python -m unittest discover -s build/scratch/tests", "1 failed", "the test goes red"),
            ("./app export missing", "exit 2 (as required)", "")), [])

    def test_a_test_red_before_the_build_passes_when_named_as_the_baseline_does(self):
        row = (SUITE, "12 passed, 1 failed", "pre-existing: tests.test_cli.Cli.test_missing_file")
        self.assertEqual(len(self.judged(row)), 1)  # no baseline
        write(self.spec, os.path.join(".run", "handoff", "baseline.md"),
              "# Baseline\n- `tests.test_cli.Cli.test_missing_file`\n")
        self.assertEqual(self.judged(row), [])
        self.assertEqual(len(self.judged((SUITE, "11 passed, 2 failed", row[2]))), 1)  # one more than it names
        self.assertEqual(len(self.judged((SUITE, row[1], "pre-existing: test_another_one"))), 1)
        self.assertEqual(len(self.judged((SUITE, row[1], "tests.test_cli.Cli.test_missing_file"))), 1)

    def test_a_green_baseline_excuses_nothing(self):
        write(self.spec, os.path.join(".run", "handoff", "baseline.md"), "none: no failing tests\n")
        self.assertEqual(len(self.judged((SUITE, "12 passed, 1 failed", "pre-existing: test_missing_file"))), 1)

    def test_with_settings_only_the_projects_runs_can_be_red(self):
        spec = os.path.join(self.spec, "001-export")
        write(self.spec, "engineering-loop.md",
              "- Unit tests: `python3 -m unittest discover -s tests`\n- Lint / format / type check: `./check.sh`\n")
        os.makedirs(spec)

        def judged(command, result):
            write(spec, "verify.md", record((command, result, "")))
            return len(not_all_pass(spec, cannot_tell=True))

        for command, result in (("python wordcount.py --top 0", "exit 2 each, as R2 requires"),
                                ("./app export missing", "exit 1")):
            with self.subTest(command):
                self.assertEqual(judged(command, result), 0)
        for command in ("pytest", "python -m unittest discover -s tests -v", "python3 -m unittest tests/test_a.py",
                        "cd x && pytest -q", "bash -c 'pytest -q'", "TOP=1 ./check.sh src", "cd x; npm test"):
            with self.subTest(command):
                self.assertEqual(judged(command, "exit 1, expected"), 1)

    def test_with_no_command_in_the_settings_every_row_is_judged(self):
        self.assertEqual(len(self.judged(("./app export missing", "exit 2", ""))), 1)

    def test_seal_keeps_the_baseline_for_a_check_after_run_is_gone(self):
        write(self.spec, os.path.join(".run", "handoff", "baseline.md"), "- tests/test_a.py::test_old\n")
        keep_baseline(self.spec)
        os.remove(os.path.join(self.spec, ".run", "handoff", "baseline.md"))
        self.assertEqual(self.judged((SUITE, "1 failed", "pre-existing tests/test_a.py::test_old")), [])


if __name__ == "__main__":
    unittest.main()
