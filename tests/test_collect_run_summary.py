"""Tests for collect_run_summary.py."""
import os
import tempfile
import unittest

from helpers import run_script, write
from test_check_coverage import PLAN, SPEC


class CollectRunSummary(unittest.TestCase):
    """collect_run_summary.py record and write."""

    def setUp(self):
        """Create a spec folder with a spec and a plan."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", SPEC)
        write(self.spec_dir, "plan.md", PLAN.replace("| high | no |", "| low | no |"))

    def record(self, kind, *args):
        """Record one event and require it to succeed."""
        code, out, err = run_script("collect_run_summary.py", "record", self.spec_dir, kind, *args)
        self.assertEqual(code, 0, out + err)

    def summary(self, *args):
        """Write the summary and return its text."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir, *args)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read()

    def row(self, text, first_cell):
        """Return the cells of the table row that starts with first_cell."""
        line = next(line for line in text.splitlines() if line.startswith(f"| {first_cell} |"))
        return [cell.strip() for cell in line.strip("|").split("|")]

    def test_counts_rounds_findings_refusals_and_spend(self):
        self.record("guardrails", "--policies", "scan-secrets (production), protect-main-branch (production)")
        self.record("question", "--count", "2")
        self.record("skip", "--stage", "plan", "--agent", "explorer-agent", "--why", "quick work")
        self.record("agent", "--stage", "build", "--agent", "implementer-agent", "--task", "T01", "--tokens", "1200",
                    "--wrong-report")
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--blocking", "1",
                    "--non-blocking", "2", "--tokens", "800")
        self.record("fix-round", "--stage", "build", "--task", "T01")
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--blocking", "0",
                    "--non-blocking", "1")
        self.record("refusal", "--policy", "scan-secrets", "--agent", "implementer-agent", "--where", "commit",
                    "--rounds", "1")
        self.record("refusal", "--policy", "scan-secrets", "--agent", "implementer-agent", "--where", "commit",
                    "--rounds", "1", "--needed-person")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2",
                    "--commit", "a1b2c3d", "--commit", "e4f5a6b")
        text = self.summary("--result", "PR open #7")
        self.assertIn("# Run summary 001: Export", text)
        self.assertIn("- Result: PR open #7 · Started ", text)
        self.assertIn("Questions asked of the user: 2 · Decisions made: 1 (1 low confidence: D1)", text)
        self.assertEqual(
            self.row(text, "build")[1:],
            ["implementer-agent ×1, reviewer-agent ×2", "", "implementer-agent 0 / 0, reviewer-agent 1 / 3", "1", "1",
             "2,000 tokens (2 of 3 agent runs measured)"],
        )
        self.assertEqual(self.row(text, "plan")[2], "explorer-agent (quick work)")
        self.assertEqual(self.row(text, "T01")[1:], ["small", "2 / 2", "1", "a1b2c3d, e4f5a6b"])
        self.assertEqual(self.row(text, "scan-secrets")[1:], ["2", "implementer-agent", "commit", "2", "yes (1)"])
        self.assertIn("- Guardrails: scan-secrets (production), protect-main-branch (production)", text)

    def test_spend_nobody_reported_is_unmeasured(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent", "--blocking", "0")
        self.assertEqual(self.row(self.summary(), "spec")[6], "unmeasured")

    def test_unfilled_fields_stay_as_placeholders(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        text = self.summary()
        self.assertIn("- Result: [merged #PR | PR open #PR | stopped: reason]", text)
        self.assertIn("- Guardrails: not recorded", text)

    def models(self):
        """Return the Models line of the summary."""
        return next(line for line in self.summary().splitlines() if line.startswith("- Models:"))

    def test_model_is_accepted_on_agent_and_start(self):
        self.record("start", "--stage", "build", "--agent", "builder-agent", "--model", "sonnet")
        self.record("agent", "--stage", "build", "--agent", "builder-agent", "--model", "sonnet")
        with open(os.path.join(self.spec_dir, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().count('"model": "sonnet"'), 2)

    def test_models_line_shows_inherit_one_model_mixed_and_not_recorded(self):
        self.record("agent", "--stage", "plan", "--agent", "explorer-agent", "--model", "inherit")
        self.record("agent", "--stage", "build", "--agent", "builder-agent", "--model", "opus")
        self.record("agent", "--stage", "build", "--agent", "implementer-agent", "--model", "opus")
        self.record("start", "--stage", "build", "--agent", "reviewer-agent", "--model", "haiku")
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent", "--model", "sonnet")
        self.assertEqual(self.models(), "- Models: explore inherit · write opus · review mixed (haiku, sonnet)")

    def test_models_line_says_not_recorded_when_no_event_carries_a_model(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        self.assertEqual(self.models(), "- Models: explore not recorded · write not recorded · review not recorded")

    def budget(self, *args):
        """Run the budget check for the spec folder."""
        return run_script("collect_run_summary.py", "budget", self.spec_dir, *args)

    def test_budget_with_no_run_yet_and_no_limit_is_ok(self):
        code, out, _ = self.budget()
        self.assertEqual(code, 0, out)
        self.assertIn("0 of no limit agent runs", out)

    def test_budget_counts_agent_runs_against_the_limit(self):
        for _ in range(2):
            self.record("agent", "--stage", "build", "--agent", "implementer-agent", "--tokens", "500")
        self.record("fix-round", "--stage", "build")
        self.assertEqual(self.budget("--runs", "3")[0], 0)
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 0, out)
        self.assertIn("3 of 3 agent runs", out)
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 1)
        self.assertIn("4 agent runs, limit 3", out)
        self.assertIn("2 agent run(s) reported no token count", out)

    def test_budget_counts_tokens_against_the_limit(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent", "--tokens", "1200")
        self.assertEqual(self.budget("--tokens", "5000")[0], 0)
        code, out, _ = self.budget("--tokens", "1000")
        self.assertEqual(code, 1)
        self.assertIn("1,200 tokens, limit 1,000", out)

    def test_budget_reads_its_limits_from_the_settings_file_beside_the_spec_folder(self):
        write(os.path.dirname(self.spec_dir), "engineering-loop.md", "- Budget per run: [1] agent runs · [none] tokens\n")
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        self.assertEqual(self.budget()[0], 0)
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        self.assertEqual(self.budget()[0], 1)

    def test_agents_started_count_against_the_budget_before_they_finish(self):
        for agent in ("reviewer-agent", "security-reviewer-agent"):
            self.record("start", "--stage", "build", "--agent", agent, "--task", "T01")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 3 agent runs", out)
        self.assertIn("2 agent run(s) in flight", out)
        self.record("start", "--stage", "build", "--agent", "implementer-agent")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 0, out)
        self.assertIn("3 of 3 agent runs", out)
        self.record("start", "--stage", "build", "--agent", "implementer-agent")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 1)
        self.assertIn("4 agent runs, limit 3", out)

    def test_budget_prints_runs_in_flight_and_runs_with_no_token_count_separately(self):
        for _ in range(3):
            self.record("start", "--stage", "build", "--agent", "implementer-agent")
        self.record("agent", "--stage", "build", "--agent", "implementer-agent", "--tokens", "500")
        self.record("agent", "--stage", "build", "--agent", "implementer-agent")
        _, out, _ = self.budget("--runs", "10")
        self.assertIn("3 of 10 agent runs; 500 of no limit tokens", out)
        self.assertIn("1 agent run(s) in flight", out)
        self.assertIn("1 agent run(s) reported no token count", out)

    def test_runs_recorded_without_a_start_still_count(self):
        self.record("start", "--stage", "spec", "--agent", "spec-critic-agent")
        for _ in range(2):
            self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        self.assertIn("2 of 5 agent runs", self.budget("--runs", "5")[1])

    def test_the_summary_tables_ignore_start_events(self):
        self.record("start", "--stage", "plan", "--agent", "planner-agent")
        self.record("start", "--stage", "spec", "--agent", "spec-critic-agent")
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        text = self.summary()
        self.assertEqual(self.row(text, "spec")[1], "spec-critic-agent ×1")
        self.assertEqual(self.row(text, "plan")[1:], ["", "", "", "", "", ""])

    def test_a_start_needs_its_stage_and_agent(self):
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "start", "--stage", "build")
        self.assertEqual(code, 2)
        self.assertIn("--agent", err)

    def test_event_missing_a_field_is_an_input_error(self):
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "refusal", "--policy", "x")
        self.assertEqual(code, 2)
        self.assertIn("--agent, --where", err)

    def test_write_without_a_log_is_an_input_error(self):
        code, _, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 2)

    def test_damaged_log_is_an_input_error(self):
        write(self.spec_dir, ".run/run-log.jsonl", "not json\n")
        code, _, err = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 2)
        self.assertIn("line 1", err)


if __name__ == "__main__":
    unittest.main()
