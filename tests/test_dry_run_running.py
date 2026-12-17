"""PERF-TEXT: a dry run records "running" when it starts; a run never reported counts as failed, so clean keeps it."""
import json
import os
import unittest

from helpers import run_script
from test_dry_run import Sandbox

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}


class RunningRun(Sandbox):
    """A run that has started and may or may not report."""

    def setUp(self):
        """Start a dry run and no more."""
        self.begin()

    def last_report(self):
        """Return the last_report the person's record holds for the sandbox."""
        record = os.path.join(self.person["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json")
        with open(record, encoding="utf-8") as handle:
            return json.load(handle)[self.sandbox].get("last_report")

    def test_start_records_running(self):
        self.assertEqual(self.last_report(), "running")

    def test_a_run_cut_off_before_any_report_is_kept_by_a_plain_clean(self):
        self.git(self.production, "checkout", "-q", "-b", "loop/001-top-words")  # a run that worked, then was cut off
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 2, err)
        self.assertIn("never reported", err)
        self.assertIn("--failed-too", err)
        self.assertTrue(os.path.isdir(self.sandbox))
        self.assertEqual(self.last_report(), "running")

    def test_a_person_removes_a_run_that_never_reported_with_failed_too(self):
        own_terminal = {**self.person, **PERSON}
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, "--failed-too", env=own_terminal)
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_a_report_overwrites_running_with_its_result(self):
        self.assertEqual(self.report()[0], 1)
        self.assertEqual(self.last_report(), "fail")
        self.complete()
        self.assertEqual(self.report(self.sandbox)[0], 0)
        self.assertEqual(self.last_report(), "pass")

    def test_a_run_that_reported_a_pass_is_cleaned_as_before(self):
        """The control: only a run that never reported is kept."""
        self.complete()
        self.assertEqual(self.report(self.sandbox)[0], 0)
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(self.sandbox))


if __name__ == "__main__":
    unittest.main()
