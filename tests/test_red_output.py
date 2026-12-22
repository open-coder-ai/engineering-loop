"""Tests for the red line: each runner's real failing line is accepted, and a setup failure never is."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
from collect_run_summary_record import red_refusal  # noqa: E402

with open(os.path.join(os.path.dirname(__file__), "fixtures", "red_output.json"), encoding="utf-8") as handle:
    CASES = json.load(handle)


class RunnerLines(unittest.TestCase):
    """What red --output accepts, decided by the error that was raised."""

    def test_each_runners_failing_line_is_accepted(self):
        for case in CASES["accept"]:
            with self.subTest(case["line"]):
                self.assertEqual(red_refusal(case["test"], case["line"]), "")

    def test_an_import_syntax_or_collection_error_is_no_proof(self):
        for case in CASES["setup"]:
            with self.subTest(case["line"]):
                self.assertIn("setup failure", red_refusal(case["test"], case["line"]))

    def test_a_pass_line_a_bare_file_header_and_another_tests_line_are_refused(self):
        for case in CASES["refused"]:
            with self.subTest(case["line"]):
                self.assertNotEqual(red_refusal(case["test"], case["line"]), "")


if __name__ == "__main__":
    unittest.main()
