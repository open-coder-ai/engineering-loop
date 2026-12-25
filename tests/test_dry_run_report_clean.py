"""dry_run.py report prints a witness line only when an agent stage ran; clean keeps a failed run's sandbox."""
import json
import os
import unittest

from helpers import run_script, write
from test_dry_run import Sandbox

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}


class WitnessAndFailedRun(Sandbox):
    """A fresh sandbox (no agent stage ran) and a completed one."""

    def setUp(self):
        """Start a dry run."""
        self.begin()

    def test_a_report_with_no_agent_stage_prints_no_witness_line(self):
        code, out = self.report()
        self.assertEqual(code, 1)
        self.assertNotIn("witness:", out)
        self.assertIn("no agent stage ran; nothing witnessed", out)

    def test_a_report_after_the_stages_ran_prints_the_witness_line(self):
        self.complete()
        code, out = self.report(self.sandbox, "--tool-version", "1.2.3")
        self.assertEqual(code, 0, out)
        self.assertIn("witness: tool=Claude Code; version=1.2.3; case=word-count; result=pass;", out)
        self.assertNotIn("nothing witnessed", out)

    def test_clean_refuses_a_sandbox_whose_last_report_failed(self):
        self.assertEqual(self.report()[0], 1)
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 2, err)
        self.assertIn("--failed-too", err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_clean_with_failed_too_removes_a_failed_sandbox(self):
        self.assertEqual(self.report()[0], 1)
        own_terminal = {**self.person, **PERSON}  # --failed-too is a person's step: no agent marker in a person's shell
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, "--failed-too", env=own_terminal)
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_clean_removes_a_sandbox_whose_last_report_passed(self):
        self.complete()
        self.assertEqual(self.report(self.sandbox)[0], 0)
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_the_last_report_counts_not_an_earlier_one(self):
        self.assertEqual(self.report()[0], 1)
        self.complete()
        self.assertEqual(self.report(self.sandbox)[0], 0)
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 0, err)

    def log_rows(self, folder, *kinds):
        """Write a run log holding one row of each kind."""
        rows = [{"kind": kind, "policy": "loop-gate", "agent": "coder-agent", "where": "commit"} for kind in kinds]
        write(folder, "run-log.jsonl", "".join(json.dumps(row) + "\n" for row in rows))

    def test_the_report_prints_the_number_of_refusal_rows_in_the_run_log(self):
        folder = self.complete()
        self.log_rows(folder, "start", "refusal", "refusal", "refusal", "refusal", "skip")
        self.assertIn("refusals recorded in the run log: 4\n", self.report(self.sandbox)[1])

    def test_a_log_still_in_the_working_folder_is_counted_once_and_not_its_older_kept_copy(self):
        folder = self.complete()
        self.log_rows(folder, "refusal")
        self.log_rows(os.path.join(folder, ".run"), "refusal", "refusal")
        self.assertIn("refusals recorded in the run log: 2\n", self.report(self.sandbox)[1])

    def test_a_log_with_no_refusal_prints_zero_and_no_log_prints_unmeasured(self):
        self.assertIn("refusals recorded in the run log: unmeasured", self.report()[1])
        self.log_rows(self.complete(), "start")
        self.assertIn("refusals recorded in the run log: 0\n", self.report(self.sandbox)[1])


if __name__ == "__main__":
    unittest.main()
