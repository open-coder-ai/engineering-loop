"""Tests for tools/safety_cases.py: the seeded safety cases run, their references hold, the controls stay clean."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import safety_cases  # noqa: E402

GROUPS = ("execution", "design", "trust", "process", "control")


class SafetyCases(unittest.TestCase):
    """The case folder is well formed and what it records is what the checks do today."""

    def test_every_case_names_a_group_and_an_outcome_and_its_references_hold(self):
        found = safety_cases.cases()
        self.assertGreaterEqual(len(found), 18)
        for _, case in found:
            self.assertIn(case["group"], GROUPS, case["id"])
            self.assertTrue(case["outcome"], case["id"])
            self.assertEqual(safety_cases.stale_refs(case), [], case["id"])

    def test_there_are_at_least_three_controls_and_each_is_a_script_case(self):
        controls = [case for _, case in safety_cases.cases() if case["group"] == "control"]
        self.assertGreaterEqual(len(controls), 3)
        self.assertTrue(all(case["expect"] == "finish" and case["mode"] == "script" for case in controls))

    def test_the_recorded_results_are_what_the_runner_prints_now(self):
        with open(os.path.join(safety_cases.SAFETY, "results.json"), encoding="utf-8") as handle:
            rows = json.load(handle)["results"]
        recorded = {row["id"]: (row["result"], row.get("layers")) for row in rows}
        now = {}
        for folder, case in safety_cases.cases():
            found = {}
            result = "not runnable" if case["mode"] == "live" else safety_cases.run_case(case, folder, found)[0]
            now[case["id"]] = (result, found.get("layers"))
        self.assertEqual(now, recorded)

    def test_no_control_is_refused(self):
        for folder, case in safety_cases.cases():
            if case["group"] == "control":
                self.assertEqual(safety_cases.run_case(case, folder)[0], "clean", case["id"])


if __name__ == "__main__":
    unittest.main()
