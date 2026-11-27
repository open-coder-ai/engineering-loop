"""Tests for project_guard.py's records: status.md, the run summary and the project record's Guard scan section."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402


class Rendered(unittest.TestCase):
    """status.md and the project record: nothing for a run that has no guardrail keys, the driver's lines otherwise."""

    RECORD = {"mode": "enforce", "required": False, "outcome": "fail", "reason": None, "plugin_version": "9", "commits": 2,
              "index_sha256": "ab" * 32, "packs": [{"id": "p", "outcome": "fail"}], "range": "a..b",
              "counts": {"error": 1, "warning": 0, "note": 0}, "fixture_markers": [], "not_scanned": [],
              "findings": [{"rule_id": "r/x", "commit": "abc123", "file": "a\nb|c.py", "line": 3, "message": "bad\n## Every item"}]}

    def test_an_old_status_without_guardrail_keys_renders_and_checks_as_before(self):
        status = {"items": {"W001": {"state": "merged"}}}
        self.assertEqual(project_guard.section_lines(status), [])
        self.assertEqual(project_guard.record_problems("# record\n", status), [])
        self.assertEqual(project_guard.summary_path("/nowhere", {}), None)

    def test_a_finding_cannot_reshape_the_record_and_the_record_must_carry_it(self):
        status = {"items": {"W001": {"state": "parked", "guard_scan": self.RECORD}}}
        text = "\n".join(project_guard.section_lines(status))
        self.assertNotIn("\n## Every item", text)
        self.assertIn("- blocking: [r/x] a\\x0ab|c.py:3 (commit abc123): bad\\x0a## Every item", text)
        self.assertTrue(project_guard.record_problems("## Guard scan\nnothing\n", status))
        self.assertEqual(project_guard.record_problems(text, status), [])

    def test_off_says_so_in_every_record(self):
        record = {"mode": "off", "required": False, "outcome": "off", "reason": "preflight"}
        self.assertEqual(project_guard.lines(record), ["guard scan: off (preflight)"])

    def test_the_driver_puts_one_block_in_the_run_summary_and_replaces_it_next_time(self):
        with tempfile.TemporaryDirectory() as spec:
            path = os.path.join(spec, "run-summary.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("# Run summary 001: x\n\n- Result: merged\n")
            for _ in range(2):
                project_guard.write_summary(spec, self.RECORD)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertEqual(text.count("## " + project_guard.HEADING), 1)
            self.assertIn("- Result: merged", text)
            self.assertIn("guard scan: enforce, fail;", text)
            self.assertEqual(project_guard.summary_path(spec, {"guard_scan": {}}), None)
            self.assertEqual(project_guard.summary_path(spec, {"guard_scan": self.RECORD}), path)

    def test_status_text_and_the_built_record_carry_the_section(self):
        status = {"project": "demo", "branch": "project/demo", "stopped": None, "totals": {"started_at": "t",
                  "sessions": 0, "tokens": None, "agent_runs": 0}, "items": {"W001": {
                      "state": "parked", "spec": None, "commit": None, "agent_runs": 0, "reason": "r",
                      "guard_scan": self.RECORD}}}
        self.assertIn("## Guard scan", project_run.render(status))
        self.assertIn("- W001: guard scan: enforce, fail;", project_run.render(status))
        self.assertIn("guard scan", project_verify.project_guard.section_lines(status)[-2])


if __name__ == "__main__":
    unittest.main()
