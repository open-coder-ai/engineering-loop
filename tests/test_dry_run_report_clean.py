"""dry_run.py report prints a witness line only when an agent stage ran; clean keeps a failed run's sandbox."""
import os
import unittest

from helpers import run_script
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


if __name__ == "__main__":
    unittest.main()
