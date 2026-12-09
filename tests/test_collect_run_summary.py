"""Tests for collect_run_summary.py."""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

try:
    import resource
except ImportError:
    resource = None

from helpers import SCRIPTS, RepoCase, run_script, write
from test_check_coverage import PLAN, SPEC


NO_LIMIT = "- Budget per run: [none] agent runs · [none] tokens\n"


class CollectRunSummary(unittest.TestCase):
    """collect_run_summary.py record and write."""

    def setUp(self):
        """Create a spec folder with a spec and a plan."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", SPEC)
        write(folder.name, "engineering-loop.md", NO_LIMIT)
        write(self.spec_dir, "plan.md", PLAN.replace("| high | no |", "| low | no |"))

    def record(self, kind, *args):
        """Record one event and require it to succeed."""
        code, out, err = run_script("collect_run_summary.py", "record", self.spec_dir, kind, *args)
        self.assertEqual(code, 0, out + err)

    def ran(self, *args):
        """Record an agent's start and then its return, as the rules say, with the same stage, agent and task."""
        self.record("start", *args[:args.index("--agent") + 2])
        self.record("agent", *args)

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

    def test_summary_says_blocking_findings_tested_none_recorded(self):
        self.record("stage", "--stage", "build")
        self.assertIn("- Blocking findings tested: none recorded", self.summary())

    def test_counts_rounds_findings_refusals_and_spend(self):
        self.record("guardrails", "--policies", "scan-secrets (production), protect-main-branch (production)")
        self.record("question", "--count", "2")
        self.record("skip", "--stage", "plan", "--agent", "explorer-agent", "--why", "quick work")
        self.ran("--stage", "build", "--agent", "implementer-agent", "--task", "T01", "--tokens", "1200",
                 "--wrong-report")
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--blocking", "1",
                 "--non-blocking", "2", "--tokens", "800")
        self.record("fix-round", "--stage", "build", "--task", "T01")
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--blocking", "0",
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
        self.assertEqual(self.row(text, "T01")[1:], ["small", "2 / 2", "unmeasured", "unmeasured", "1", "a1b2c3d, e4f5a6b"])
        self.assertEqual(self.row(text, "scan-secrets")[1:], ["2", "implementer-agent", "commit", "2", "yes (1)"])
        self.assertIn("- Guardrails: scan-secrets (production), protect-main-branch (production)", text)

    def test_spend_nobody_reported_is_unmeasured(self):
        self.ran("--stage", "spec", "--agent", "spec-critic-agent", "--blocking", "0")
        self.assertEqual(self.row(self.summary(), "spec")[6], "unmeasured")

    def test_an_agent_both_skipped_and_run_in_a_stage_appears_once_as_run(self):
        self.record("skip", "--stage", "build", "--agent", "security-reviewer-agent", "--why", "no risky files")
        self.record("skip", "--stage", "build", "--agent", "test-author-agent", "--why", "no tests asked")
        self.ran("--stage", "build", "--agent", "security-reviewer-agent", "--task", "T01")
        self.record("skip", "--stage", "build", "--agent", "security-reviewer-agent", "--why", "skipped again")
        row = self.row(self.summary(), "build")
        self.assertEqual((row[1], row[2]), ("security-reviewer-agent ×1", "test-author-agent (no tests asked)"))

    def test_unfilled_fields_stay_as_placeholders(self):
        self.ran("--stage", "spec", "--agent", "spec-critic-agent")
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
        self.ran("--stage", "plan", "--agent", "explorer-agent", "--model", "inherit")
        self.ran("--stage", "build", "--agent", "builder-agent", "--model", "opus")
        self.ran("--stage", "build", "--agent", "implementer-agent", "--model", "opus")
        self.record("start", "--stage", "build", "--agent", "reviewer-agent", "--model", "haiku")
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent", "--model", "sonnet")
        self.assertEqual(self.models(), "- Models: explore inherit · write opus · review mixed (haiku, sonnet)")

    def test_models_line_says_not_recorded_when_no_event_carries_a_model(self):
        self.ran("--stage", "spec", "--agent", "spec-critic-agent")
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
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 0, out)
        self.assertIn("2 of 3 agent runs", out)
        self.record("agent", "--stage", "build", "--agent", "reviewer-agent")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 1)
        self.assertIn("3 agent runs, limit 3", out)
        self.assertIn("1 agent run(s) reported no token count", out)

    def test_budget_counts_tokens_against_the_limit(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent", "--tokens", "1200")
        self.assertEqual(self.budget("--tokens", "5000")[0], 0)
        code, out, _ = self.budget("--tokens", "1000")
        self.assertEqual(code, 1)
        self.assertIn("1,200 tokens, limit 1,000", out)

    def test_budget_reads_its_limits_from_the_settings_file_beside_the_spec_folder(self):
        write(os.path.dirname(self.spec_dir), "engineering-loop.md", "- Budget per run: [1] agent runs · [none] tokens\n")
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
        self.assertEqual(code, 1)
        self.assertIn("3 agent runs, limit 3", out)

    def settings(self, line):
        """Write the settings file beside the spec folder with one budget line."""
        write(os.path.dirname(self.spec_dir), "engineering-loop.md", line + "\n")

    def test_a_finite_token_limit_with_a_run_that_reported_no_usage_is_reached(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        code, out, _ = self.budget("--tokens", "1000")
        self.assertEqual(code, 1)
        self.assertIn("token budget cannot be checked: 1 run(s) reported no usage", out)

    def test_the_unmeasured_refusal_names_the_remedy(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        self.assertIn("set the token budget to none in the settings file", self.budget("--tokens", "1000")[1])

    def test_question_count_defaults_to_one_and_an_explicit_zero_counts_zero(self):
        self.record("question")
        self.record("question", "--count", "0")
        self.record("question", "--count", "2")
        self.assertIn("Questions asked of the user: 3", self.summary())

    def test_a_reported_zero_is_kept_and_does_not_block_a_token_limit(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent", "--tokens", "0")
        self.assertIn('"tokens": 0', pathlib.Path(self.spec_dir, ".run", "run-log.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(self.budget("--tokens", "1000")[0], 0)

    def test_a_budget_line_with_commas_is_read(self):
        self.settings("- Budget per run: [2] agent runs · [500,000] tokens")
        self.assertIn("0 of 2 agent runs; 0 of 500,000 tokens", self.budget()[1])

    def test_a_malformed_budget_value_is_refused_not_read_as_no_limit(self):
        for line in ("- Budget per run: [2] agent runs · [500k] tokens", "- Budget per run: [80 000] agent runs · [none] tokens",
                     "- Budget per run: lots"):
            self.settings(line)
            code, out, err = self.budget()
            self.assertNotEqual(code, 0, line)
            self.assertIn("Budget per run", out + err)

    def test_a_command_line_limit_cannot_raise_the_settings_files_limit(self):
        self.settings("- Budget per run: [1] agent runs · [100] tokens")
        self.record("start", "--stage", "build", "--agent", "builder-agent")
        code, out, _ = self.budget("--runs", "99999", "--tokens", "99999999")
        self.assertEqual(code, 1, out)
        self.assertIn("limit 1", out)
        self.assertEqual(self.budget("--runs", "0")[0], 1)

    def test_a_command_line_limit_can_lower_a_limit_of_none(self):
        self.assertEqual(self.budget("--runs", "1")[0], 0)
        self.record("start", "--stage", "build", "--agent", "builder-agent")
        self.assertEqual(self.budget("--runs", "1")[0], 1)

    def test_negative_limits_and_counts_are_refused(self):
        for args in (("budget", "--runs", "-1"), ("budget", "--tokens", "-5"), ("begin", "--stage", "build", "--agent",
                     "builder-agent", "--tokens", "-1"), ("record", "agent", "--stage", "build", "--agent", "x",
                                                         "--tokens", "-4100"), ("record", "agent", "--blocking", "-1")):
            code, out, err = run_script("collect_run_summary.py", args[0], self.spec_dir, *args[1:])
            self.assertEqual(code, 2, args)
            self.assertIn("whole number", err)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, ".run", "run-log.jsonl")))

    def test_a_cancelled_record_needs_an_open_start(self):
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "cancelled", "--stage", "build",
                                  "--agent", "reviewer-agent")
        self.assertEqual(code, 2)
        self.assertIn("no open start", err)
        self.ran("--stage", "build", "--agent", "reviewer-agent")
        self.assertEqual(run_script("collect_run_summary.py", "record", self.spec_dir, "cancelled", "--stage", "build",
                                    "--agent", "reviewer-agent")[0], 2)
        self.record("start", "--stage", "build", "--agent", "reviewer-agent")
        self.record("cancelled", "--stage", "build", "--agent", "reviewer-agent")

    def test_a_missing_settings_file_or_budget_line_is_refused_with_the_remedy(self):
        os.remove(os.path.join(os.path.dirname(self.spec_dir), "engineering-loop.md"))
        for command in ("budget", "begin"):
            extra = ("--stage", "build", "--agent", "builder-agent") if command == "begin" else ()
            code, _, err = run_script("collect_run_summary.py", command, self.spec_dir, *extra)
            self.assertEqual(code, 2, command)
            self.assertIn("Budget per run: N agent runs · none tokens", err)
        self.settings("- Stage: build")
        self.assertEqual(self.budget()[0], 2)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, ".run", "run-log.jsonl")))

    def test_a_unicode_digit_in_a_budget_value_is_a_clean_refusal(self):
        self.settings("- Budget per run: [\u00b2] agent runs · [none] tokens")
        code, out, err = self.budget()
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", out + err)
        self.assertIn("whole number or none", out + err)

    def test_the_third_plan_gap_for_a_task_fails_it(self):
        for number in (1, 2):
            code, out, _ = run_script("collect_run_summary.py", "record", self.spec_dir, "plan-gap", "--task", "T01",
                                      "--why", f"gap {number}")
            self.assertEqual(code, 0, out)
        self.record("plan-gap", "--task", "T02", "--why", "other task")
        self.assertIn("PLAN GAPs: T01 ×2, T02 ×1", self.summary())
        code, out, _ = run_script("collect_run_summary.py", "record", self.spec_dir, "plan-gap", "--task", "T01",
                                  "--why", "gap 3")
        self.assertEqual(code, 1)
        self.assertIn("third PLAN GAP: the task fails", out)
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "plan-gap", "--task", "T01")
        self.assertEqual(code, 2, err)

    def test_the_second_spec_gap_in_a_run_fails_its_task(self):
        code, out, _ = run_script("collect_run_summary.py", "record", self.spec_dir, "spec-gap", "--task", "T01",
                                  "--why", "R2 cannot be met")
        self.assertEqual(code, 0, out)
        code, out, _ = run_script("collect_run_summary.py", "record", self.spec_dir, "spec-gap", "--task", "T02",
                                  "--why", "R3 cannot be met")
        self.assertEqual(code, 1)
        self.assertIn("second SPEC GAP in this run", out)

    def test_the_summary_says_no_plan_gap_when_none_is_recorded(self):
        self.record("stage", "--stage", "build")
        self.assertIn("- PLAN GAPs: none recorded", self.summary())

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

    def test_a_run_with_limit_n_may_start_n_agents_and_the_next_budget_check_says_reached(self):
        for number in range(1, 4):
            self.assertEqual(self.budget("--runs", "3")[0], 0, number)
            self.ran("--stage", "build", "--agent", "implementer-agent")
        code, out, _ = self.budget("--runs", "3")
        self.assertEqual(code, 1)
        self.assertIn("budget: REACHED", out)

    def test_write_succeeds_after_the_budget_is_reached_when_no_agent_was_started_past_it(self):
        for _ in range(2):
            self.ran("--stage", "build", "--agent", "implementer-agent")
        self.assertEqual(self.budget("--runs", "2")[0], 1)
        text = self.summary("--result", "stopped: budget reached")
        self.assertIn("Result: stopped: budget reached", text)

    def test_a_cancelled_start_pairs_with_its_start_so_write_succeeds(self):
        self.ran("--stage", "build", "--agent", "implementer-agent")
        self.record("start", "--stage", "build", "--agent", "reviewer-agent")
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1, out)
        self.record("cancelled", "--stage", "build", "--agent", "reviewer-agent")
        text = self.summary("--result", "stopped: interrupted")
        self.assertEqual(self.row(text, "build")[1], "implementer-agent ×1")
        self.assertEqual(self.row(text, "build")[5], "0")

    def test_a_cancelled_start_does_not_count_as_an_agent_run_in_the_budget(self):
        self.record("start", "--stage", "build", "--agent", "reviewer-agent")
        self.assertEqual(self.budget("--runs", "1")[0], 1)
        self.record("cancelled", "--stage", "build", "--agent", "reviewer-agent")
        self.assertEqual(self.budget("--runs", "1")[0], 0)

    def test_a_cancelled_record_without_a_start_is_refused_by_write(self):
        write(self.spec_dir, ".run/run-log.jsonl",
              '{"agent": "reviewer-agent", "kind": "cancelled", "stage": "build", "time": "2026-01-01 00:00 UTC"}\n')
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1)
        self.assertIn("reviewer-agent", out)

    def test_a_cancelled_record_needs_its_stage_and_agent(self):
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "cancelled")
        self.assertEqual(code, 2, err)

    def test_the_summary_tables_ignore_start_events(self):
        self.record("start", "--stage", "spec", "--agent", "spec-critic-agent")
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        text = self.summary()
        self.assertEqual(self.row(text, "spec")[1], "spec-critic-agent ×1")
        self.assertEqual(self.row(text, "plan")[1:], ["", "", "", "", "", ""])

    def test_write_refuses_an_agent_started_twice_and_recorded_once(self):
        for _ in range(2):
            self.record("start", "--stage", "verify", "--agent", "verifier-agent")
        self.record("agent", "--stage", "verify", "--agent", "verifier-agent")
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1, out + err)
        self.assertIn("verify", out)
        self.assertIn("verifier-agent: 2 start record(s), 1 agent record(s)", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, "run-summary.md")))

    def test_write_refuses_an_agent_recorded_without_its_start(self):
        self.record("agent", "--stage", "spec", "--agent", "spec-critic-agent")
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1)
        self.assertIn("spec-critic-agent: 0 start record(s), 1 agent record(s)", out)

    def test_write_passes_when_every_start_has_its_agent_record(self):
        for _ in range(2):
            self.record("start", "--stage", "verify", "--agent", "verifier-agent")
            self.record("agent", "--stage", "verify", "--agent", "verifier-agent")
        self.assertIn("verifier-agent ×2", self.row(self.summary(), "verify")[1])

    def test_write_refuses_a_committed_task_with_no_build_agent_run_and_names_the_stage(self):
        self.ran("--stage", "spec", "--agent", "spec-critic-agent")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2")
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1, out)
        self.assertIn("stage build: task T01", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, "run-summary.md")))

    def test_write_refuses_a_task_whose_agents_were_recorded_for_another_task(self):
        self.ran("--stage", "build", "--agent", "builder-agent", "--task", "T02")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2")
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1, out)
        self.assertIn("task T01 is recorded", out)

    def test_write_passes_a_small_path_task_with_a_builder_and_a_reviewer_run(self):
        self.ran("--stage", "build", "--agent", "builder-agent", "--task", "T01", "--model", "inherit")
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--model", "inherit")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2")
        text = self.summary()
        self.assertEqual(self.row(text, "build")[1], "builder-agent ×1, reviewer-agent ×1")
        self.assertIn("- Models: explore not recorded · write inherit · review inherit", text)

    def test_a_build_agent_with_no_task_covers_the_only_task_but_not_two(self):
        self.ran("--stage", "build", "--agent", "builder-agent")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2")
        self.assertEqual(self.row(self.summary(), "build")[1], "builder-agent ×1")
        self.record("task", "--task", "T02", "--path", "small", "--declared", "2", "--actual", "2")
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1, out)
        self.assertIn("task T01", out)

    def test_full_path_log_with_two_tasks_and_a_verifier_still_passes(self):
        write(self.spec_dir, "verify.md", "# Verify\n")
        for task in ("T01", "T02"):
            for agent in ("test-author-agent", "implementer-agent", "reviewer-agent"):
                self.ran("--stage", "build", "--agent", agent, "--task", task, "--model", "inherit")
            self.record("task", "--task", task, "--path", "full", "--declared", "2", "--actual", "2")
        self.ran("--stage", "verify", "--agent", "verifier-agent", "--model", "inherit")
        self.assertEqual(self.row(self.summary(), "verify")[1], "verifier-agent ×1")

    def test_write_refuses_a_committed_verify_md_with_no_verifier_run(self):
        write(self.spec_dir, "verify.md", "# Verify\n")
        self.ran("--stage", "build", "--agent", "builder-agent", "--task", "T01")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2")
        code, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 1, out)
        self.assertIn("stage verify", out)
        self.ran("--stage", "verify", "--agent", "verifier-agent")
        self.summary()

    def test_a_stage_that_ran_without_an_agent_gets_a_row(self):
        self.ran("--stage", "spec", "--agent", "spec-critic-agent")
        self.assertEqual(self.row(self.summary(), "ship")[1:], ["", "", "", "", "", ""])
        self.record("stage", "--stage", "ship")
        self.assertEqual(self.row(self.summary(), "ship")[1:], ["none", "", "", "", "0", ""])

    def test_a_ci_fix_round_and_agent_in_ship_fill_its_row(self):
        self.record("stage", "--stage", "ship")
        self.record("fix-round", "--stage", "ship")
        self.ran("--stage", "ship", "--agent", "implementer-agent", "--model", "sonnet", "--tokens", "900")
        self.assertEqual(self.row(self.summary(), "ship")[1:], ["implementer-agent ×1", "", "implementer-agent 0 / 0",
                                                              "0", "1", "900 tokens"])

    def test_write_says_when_agent_runs_have_no_model(self):
        self.ran("--stage", "spec", "--agent", "spec-critic-agent")
        _, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertIn("1 agent run(s) have no model recorded", out)
        self.ran("--stage", "plan", "--agent", "explorer-agent", "--model", "inherit")
        _, out, _ = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertIn("1 agent run(s) have no model recorded", out)
        self.assertIn("explore inherit", self.models())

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

    def written(self, *args, limit=None):
        """Run write, optionally with a file-size limit on the process, and return (exit code, output)."""
        def cap():
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
        done = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "write", self.spec_dir, *args],
            capture_output=True, text=True, check=False, preexec_fn=cap if limit else None)
        return done.returncode, done.stdout + done.stderr

    def old_summary(self):
        """Write a first summary, return its path and bytes."""
        self.ran("--stage", "build", "--agent", "builder-agent", "--task", "T01", "--model", "inherit")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2")
        self.assertEqual(self.written("--result", "merged #1")[0], 0)
        path = os.path.join(self.spec_dir, "run-summary.md")
        with open(path, "rb") as handle:
            return path, handle.read()

    @unittest.skipUnless(resource is not None, "needs POSIX file-size limits")
    def test_a_write_cut_half_way_leaves_the_old_summary_whole(self):
        path, old = self.old_summary()
        new = "x" * 600
        self.assertEqual(self.written("--result", new)[0], 0)
        with open(path, "rb") as handle:
            size = len(handle.read())
        with open(path, "wb") as handle:
            handle.write(old)
        code, _ = self.written("--result", new, limit=size // 2)
        self.assertNotEqual(code, 0)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), old)

    def test_a_refused_write_leaves_the_old_summary_byte_equal(self):
        path, old = self.old_summary()
        os.remove(os.path.join(self.spec_dir, "spec.md"))
        code, _ = self.written("--result", "merged #2")
        self.assertNotEqual(code, 0)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), old)

    def test_a_good_write_leaves_no_temporary_file_beside_the_summary(self):
        self.old_summary()
        self.assertEqual([n for n in os.listdir(self.spec_dir) if n.endswith(".tmp")], [])

    def test_damaged_log_is_an_input_error(self):
        write(self.spec_dir, ".run/run-log.jsonl", "not json\n")
        code, _, err = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 2)
        self.assertIn("line 1", err)



class Findings(unittest.TestCase):
    """collect_run_summary.py findings: a saved findings file against the agent's own count line."""

    def saved(self, text):
        """Save a findings file and return its path."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return write(folder.name, "findings-review.md", text)

    def check(self, text):
        """Run the check on a file holding the text; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", "findings", self.saved(text))
        return code, out + err

    REPLY = ("blocking: src/a.py:3 the loop never ends\n"
             "non-blocking: src/a.py:9 a name is misleading\n"
             "- non-blocking: src/b.py:1 no docstring\n"
             "**blocking:** src/c.py:2 an unchecked input\n"
             "planner: yes\n"
             "findings: 2 blocking, 2 non-blocking\n")

    def test_a_reply_whose_rows_match_its_count_line_passes(self):
        code, out = self.check(self.REPLY)
        self.assertEqual(code, 0, out)
        self.assertIn("2 blocking and 2 non-blocking", out)

    def test_a_finding_with_a_line_or_paragraph_separator_inside_is_one_row(self):
        for separator in (" ", " "):
            with self.subTest(separator=hex(ord(separator))):
                code, out = self.check(f"blocking: src/a.py:3 the loop never ends{separator}it spins on an empty "
                                       "queue\nfindings: 1 blocking, 0 non-blocking\n")
                self.assertEqual(code, 0, out)
                self.assertIn("1 blocking and 0 non-blocking", out)

    def test_a_row_label_after_a_separator_inside_a_row_is_refused(self):
        for separator in ("\v", "\f", "\x85", "\u2028", "\u2029"):
            for label in ("blocking:", "non-blocking:", "- **blocking:**"):
                with self.subTest(separator=hex(ord(separator)), label=label):
                    code, out = self.check(f"non-blocking: src/a.py:3 a name is misleading{separator}{label} src/b.py:1 "
                                           "the token leaks\nfindings: 0 blocking, 1 non-blocking\n")
                    self.assertEqual(code, 1, out)
                    self.assertIn("separator", out)

    def test_a_hidden_blocking_row_is_still_a_blocking_line_to_send_back(self):
        sys.path.insert(0, SCRIPTS)
        import collect_run_summary  # noqa: PLC0415 - imported once the scripts folder is on the path
        hidden = "non-blocking: src/a.py:3 a name\u2028blocking: src/b.py:1 the token leaks"
        self.assertEqual(collect_run_summary.blocking_lines(hidden + "\nfindings: 0 blocking, 1 non-blocking\n"),
                         [hidden])

    def test_a_reply_with_no_findings_and_none_lines_passes(self):
        code, out = self.check("none: what the diff gets right: a, b.\n\n"
                               "none: the tests all assert.\n\nfindings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(code, 0, out)

    def test_a_condensed_file_with_fewer_rows_than_the_count_is_refused(self):
        lines = self.REPLY.splitlines()
        code, out = self.check("\n".join(lines[:2] + lines[-2:]) + "\n")
        self.assertEqual(code, 1)
        self.assertIn("has 1 blocking and 1 non-blocking row(s); its last line says 2 and 2", out)

    def test_labels_that_do_not_match_the_counts_are_refused(self):
        code, out = self.check(self.REPLY.replace("2 blocking, 2 non-blocking", "3 blocking, 1 non-blocking"))
        self.assertEqual(code, 1, out)

    def test_a_file_without_the_count_line_last_is_refused(self):
        for text in (self.REPLY.replace("findings: 2 blocking, 2 non-blocking\n", ""),
                     self.REPLY + "Thanks.\n", self.REPLY.replace("findings:", "Findings:"), "", "\n"):
            code, out = self.check(text)
            self.assertEqual(code, 1, text + out)
            self.assertIn("does not end with the line", out)

    def test_the_count_line_in_backticks_or_with_a_trailing_period_is_accepted(self):
        for ending in ("`findings: 2 blocking, 2 non-blocking`\n", "findings: 2 blocking, 2 non-blocking.\n",
                       "`findings: 2 blocking, 2 non-blocking`.\n", "findings: 2 blocking, 2 non-blocking  \n"):
            code, out = self.check(self.REPLY.replace("findings: 2 blocking, 2 non-blocking\n", ending))
            self.assertEqual(code, 0, ending + out)

    def test_a_backticked_count_line_is_still_checked_against_the_rows(self):
        for ending in ("`findings: 3 blocking, 2 non-blocking`\n", "findings: 2 blocking, 1 non-blocking.\n"):
            code, out = self.check(self.REPLY.replace("findings: 2 blocking, 2 non-blocking\n", ending))
            self.assertEqual(code, 1, ending + out)
            self.assertIn("non-blocking row(s); its last line says", out)

    def test_a_count_line_with_other_text_around_it_is_refused(self):
        for ending in ("see `findings: 2 blocking, 2 non-blocking`\n", "findings: 2 blocking, 2 non-blocking, done\n",
                       "``findings: 2 blocking, 2 non-blocking``\n"):
            code, out = self.check(self.REPLY.replace("findings: 2 blocking, 2 non-blocking\n", ending))
            self.assertEqual(code, 1, ending + out)
            self.assertIn("does not end with the line", out)

    def test_a_correct_reply_from_each_findings_agent_passes(self):
        replies = {
            "reviewer-agent with findings": "blocking: src/a.py:3 loop never ends; breaks T01 row 2 (**proven**)\n"
                                            "non-blocking: src/a.py:9 misleading name; T01\nfindings: 1 blocking, 1 non-blocking\n",
            "reviewer-agent, none": "none: src/a.py does what T01 says (**proven**: test output)\n"
                                    "none: the style pack holds\nfindings: 0 blocking, 0 non-blocking\n",
            "security-reviewer-agent": "blocking: src/a.py:3 attacker input reaches exec (**proven**); security pack line 2\n"
                                       "findings: 1 blocking, 0 non-blocking\n",
            "security-reviewer-agent, none": "none: the query value is bound at src/db.py:14\n"
                                             "findings: 0 blocking, 0 non-blocking\n",
            "spec-critic-agent": "non-blocking: spec.md R2 vague\nplanner: yes\nfindings: 0 blocking, 1 non-blocking\n",
            "spec-critic-agent, none": "none: R1 to R4 are testable, section by section\nplanner: yes\n"
                                       "findings: 0 blocking, 0 non-blocking\n",
            "plan-challenger-agent": "blocking: T03 has no test row\nnon-blocking: T04 name\n"
                                     "findings: 1 blocking, 1 non-blocking\n",
            "plan-challenger-agent, none": "none: coverage holds, T01 to T04 read cold\n"
                                           "findings: 0 blocking, 0 non-blocking\n",
        }
        for who, reply in replies.items():
            code, out = self.check(reply)
            self.assertEqual(code, 0, who + out)

    def test_a_blocking_finding_cannot_hide_behind_a_zero_count(self):
        for reply in ("Blocking: SQL injection\nfindings: 0 blocking, 0 non-blocking\n",
                      "BLOCKING: SQL injection\nfindings: 0 blocking, 0 non-blocking\n",
                      "non-blocking: x\nBlocking: SQL injection\nfindings: 0 blocking, 1 non-blocking\n"):
            code, out = self.check(reply)
            self.assertEqual(code, 1, reply + out)
            self.assertIn("row(s); its last line says", out)

    def test_any_line_before_the_count_that_is_not_a_row_is_refused_and_named(self):
        for line in ("## Blocking", "- a.py:3 exec of user input", "| blocking | a.py:3 | x |", "Blocking SQL injection",
                     "blocking:", "Looks fine to me", "findings: 0 blocking, 0 non-blocking", "# Findings"):
            code, out = self.check(f"none: checked\n{line}\nfindings: 0 blocking, 0 non-blocking\n")
            self.assertEqual(code, 1, line + out)
            self.assertIn("line 2 is not a finding row", out, line)
            self.assertIn(repr(line[:80]), out)

    def test_a_finding_hidden_in_a_none_or_planner_line_is_refused(self):
        for line, said in (("none: blocking: rce in a.py:3", "the word 'blocking'"),
                           ("none: Non-Blocking a.py:9 name", "the word 'blocking'"),
                           ("planner: yes blocking rce", "is not a finding row"),
                           ("planner: no, but a.py:3 runs exec", "is not a finding row")):
            code, out = self.check(f"none: checked\n{line}\nfindings: 0 blocking, 0 non-blocking\n")
            self.assertEqual(code, 1, line + out)
            self.assertIn(said, out, line)

    def test_a_counted_line_is_accepted_beside_finding_rows_and_is_not_a_finding(self):
        code, out = self.check("blocking: [behaviour] a.py:1 x\ncounted: 3 of 3 forms held at the fix commit\n"
                               "findings: 1 blocking, 0 non-blocking\n")
        self.assertEqual(code, 0, out)
        self.assertIn("1 blocking and 0 non-blocking", out)

    def test_a_counted_line_is_accepted_with_no_finding_rows(self):
        code, out = self.check("counted: 0 of 12 refused\nnone: the tests assert\n"
                               "findings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(code, 0, out)

    def test_a_counted_line_with_no_text_is_refused(self):
        for line in ("counted:", "counted:   "):
            code, out = self.check(f"blocking: a.py:1 x\n{line}\nfindings: 1 blocking, 0 non-blocking\n")
            self.assertEqual(code, 1, line + out)
            self.assertIn("line 2 is not a finding row", out)

    def test_a_counted_line_with_refused_inputs_and_no_blocking_behaviour_row_is_refused(self):
        """W3-49b: reviewer check 7, N above 0 refused inputs needs a blocking [behaviour] row."""
        for body in ("counted: 3 of 12 refused\nnone: the tests assert\nfindings: 0 blocking, 0 non-blocking\n",
                     "counted: 3 of 12 refused\nfindings: 0 blocking, 0 non-blocking\n",
                     "counted: 1 of 4 refused\nnon-blocking: a.py:1 x\nfindings: 0 blocking, 1 non-blocking\n",
                     "counted: 1 of 4 refused\nblocking: [other] a.py:1 x\nfindings: 1 blocking, 0 non-blocking\n",
                     "counted: 1 of 4 refused\nblocking: a.py:1 x\nfindings: 1 blocking, 0 non-blocking\n",
                     "COUNTED: 10 of 12 refused\nfindings: 0 blocking, 0 non-blocking\n"):
            code, out = self.check(body)
            self.assertEqual(code, 1, body + out)
            self.assertIn("blocking [behaviour] row", out, body)

    def test_a_counted_line_with_refused_inputs_and_a_blocking_behaviour_row_passes(self):
        for row in ("blocking: [behaviour] a.py:1 refuses ok.txt", "- **blocking**: [Behavior] a.py:1 refuses ok.txt"):
            code, out = self.check(f"{row}\ncounted: 3 of 12 refused\nfindings: 1 blocking, 0 non-blocking\n")
            self.assertEqual(code, 0, row + out)

    def test_a_counted_line_of_zero_refused_or_in_another_shape_never_needs_a_row(self):
        for line in ("counted: 0 of 12 refused", "counted: 0 of 0 refused", "counted: unmeasured",
                     "counted: 3 of 3 forms held at the fix commit", "counted: 2 of 5 forms tried held",
                     "counted: some refused", "counted: refused 3 of 12", "counted: 3 of twelve refused",
                     "counted: 00 of 12 refused", "counted: 3 forms tried / 3 forms held"):
            code, out = self.check(f"{line}\nfindings: 0 blocking, 0 non-blocking\n")
            self.assertEqual(code, 0, line + out)

    def test_a_finding_hidden_in_a_counted_line_is_refused(self):
        code, out = self.check("counted: blocking: rce in a.py:3\nfindings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(code, 1, out)
        self.assertIn("the word 'blocking'", out)

    def test_a_none_line_beside_finding_rows_is_refused(self):
        code, out = self.check("blocking: a.py:1 x\nnone: all fine\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual(code, 1, out)
        self.assertIn("'none:' is for no findings", out)

    def test_a_missing_file_is_an_input_error(self):
        code, _, _ = run_script("collect_run_summary.py", "findings", "/nonexistent/findings.md")
        self.assertEqual(code, 2)


class BeginEndAndSaveFindings(unittest.TestCase):
    """begin, end and save-findings: the repeated sequences in one call each."""

    REPLY = ("blocking: src/a.py:3 the loop never ends\n"
             "non-blocking: src/a.py:9 a name is misleading\n"
             "findings: 1 blocking, 1 non-blocking\n")
    CLEAN = "none: src/a.py does what task T01 says, proven by the test run\nfindings: 0 blocking, 0 non-blocking\n"

    def setUp(self):
        """Create an empty spec folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        os.makedirs(self.spec_dir)
        write(folder.name, "engineering-loop.md", NO_LIMIT)
        self.handoff = os.path.join(self.spec_dir, ".run", "handoff", "T01")

    def script(self, *args, stdin=None):
        """Run collect_run_summary.py on the spec folder; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", args[0], self.spec_dir, *args[1:], stdin=stdin)
        return code, out + err

    def events(self):
        """Return the run log's lines."""
        path = os.path.join(self.spec_dir, ".run", "run-log.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def file(self, name):
        """Return the full path of a findings file for task T01."""
        return os.path.join(self.handoff, name)

    def test_begin_records_the_start_and_prints_one_line(self):
        code, out = self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--model", "inherit")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertIn("begin: build reviewer-agent T01 recorded; budget ok (0 of no limit agent runs", out)
        self.assertEqual([(e["kind"], e["agent"], e["task"], e["model"]) for e in self.events()],
                         [("start", "reviewer-agent", "T01", "inherit")])

    def test_begin_at_the_limit_records_no_start_and_exits_1(self):
        write(os.path.dirname(self.spec_dir), "engineering-loop.md", "- Budget per run: [1] agent runs · [none] tokens\n")
        self.assertEqual(self.script("begin", "--stage", "spec", "--agent", "spec-critic-agent")[0], 0)
        code, out = self.script("begin", "--stage", "plan", "--agent", "explorer-agent")
        self.assertEqual(code, 1)
        self.assertIn("begin: REFUSED, budget REACHED (1 agent runs, limit 1)", out)
        self.assertEqual([e["kind"] for e in self.events()], ["start"])

    def test_begin_takes_the_limit_from_the_command_line_and_counts_a_start_in_flight(self):
        self.script("begin", "--stage", "build", "--agent", "builder-agent", "--runs", "2")
        self.assertEqual(self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--runs", "2")[0], 0)
        self.assertEqual(self.script("begin", "--stage", "build", "--agent", "builder-agent", "--runs", "2")[0], 1)
        self.assertEqual(len(self.events()), 2)

    def test_parallel_begin_calls_at_the_last_slot_start_only_one_agent(self):
        write(os.path.dirname(self.spec_dir), "engineering-loop.md", "- Budget per run: [1] agent runs · [none] tokens\n")
        runs = [subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "begin",
                                  self.spec_dir, "--stage", "build", "--agent", "reviewer-agent", "--task", f"T0{n}"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(1, 7)]
        codes = sorted(run.wait() for run in runs)
        for run in runs:
            run.stdout.close()
            run.stderr.close()
        self.assertEqual(codes, [0, 1, 1, 1, 1, 1])
        self.assertEqual([e["kind"] for e in self.events()], ["start"])
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, ".run", "budget.lock")))

    def test_begin_waits_while_another_begin_holds_the_budget_lock(self):
        lock = write(self.spec_dir, ".run/budget.lock", "")
        run = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "begin",
                                self.spec_dir, "--stage", "build", "--agent", "reviewer-agent"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(run.stdout.close)
        self.addCleanup(run.stderr.close)
        time.sleep(0.6)
        self.assertIsNone(run.poll())
        self.assertEqual(self.events(), [])
        os.remove(lock)
        self.assertEqual(run.wait(timeout=30), 0)
        self.assertEqual([e["kind"] for e in self.events()], ["start"])

    def test_end_refuses_a_findings_file_begin_did_not_name(self):
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                    "--findings-file", self.file("findings-review.md"))
        write(self.handoff, "findings-other.md", self.REPLY)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-other.md"))
        self.assertEqual(code, 2, out)
        self.assertIn("is not the file begin named", out)
        self.assertEqual([e["kind"] for e in self.events()], ["start"])

    def test_begin_needs_a_stage_and_an_agent(self):
        code, out = self.script("begin", "--agent", "reviewer-agent")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.events(), [])

    def test_end_records_the_return_with_tokens_and_model(self):
        code, out = self.script("end", "--stage", "build", "--agent", "implementer-agent", "--task", "T01",
                                "--tokens", "900", "--model", "sonnet", "--wrong-report")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "end: build implementer-agent T01 recorded")
        event = self.events()[0]
        self.assertEqual((event["kind"], event["tokens"], event["model"], event["wrong_report"]),
                         ("agent", 900, "sonnet", True))

    def test_end_with_a_findings_file_records_its_counts_and_says_whether_to_read_it(self):
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                    "--findings-file", self.file("findings-review.md"))
        write(self.handoff, "findings-review.md", self.REPLY)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("(findings: 1 blocking, 1 non-blocking); read ", out)
        event = self.events()[1]
        self.assertEqual((event["blocking"], event["non_blocking"]), (1, 1))
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                    "--findings-file", self.file("findings-review-round2.md"))
        write(self.handoff, "findings-review-round2.md", self.CLEAN)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review-round2.md"))
        self.assertIn("nothing blocking, the file need not be read", out)
        self.assertNotIn("read ", out.split("; ", 1)[1].replace("need not be read", ""))

    def test_end_refuses_a_count_that_the_file_does_not_hold_and_records_nothing(self):
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                    "--findings-file", self.file("findings-review.md"))
        write(self.handoff, "findings-review.md", self.REPLY.replace("1 blocking, 1", "2 blocking, 1"))
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 1)
        self.assertIn("findings: REFUSED", out)
        self.assertIn("end: REFUSED, nothing recorded", out)
        self.assertEqual([e["kind"] for e in self.events()], ["start"])

    def test_end_refuses_a_file_without_the_count_line(self):
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent",
                    "--findings-file", self.file("findings-review.md"))
        write(self.handoff, "findings-review.md", "blocking: src/a.py:3 x\n")
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent",
                                "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 1)
        self.assertEqual([e["kind"] for e in self.events()], ["start"])

    def reviewer_begun_after_a_build(self):
        """Record a build agent's run, then begin the reviewer of T01 naming its findings file; return the 'where'."""
        self.script("begin", "--stage", "build", "--agent", "implementer-agent", "--task", "T01")
        self.script("end", "--stage", "build", "--agent", "implementer-agent", "--task", "T01")
        where = ("--stage", "build", "--agent", "reviewer-agent", "--task", "T01")
        self.script("begin", *where, "--findings-file", self.file("findings-review.md"))
        self.script("record", "task", "--task", "T01", "--path", "small", "--declared", "1", "--actual", "1")
        return where

    def assert_build_cannot_pass(self):
        """Require the run summary to refuse the reviewer that has a start and no return, and write nothing."""
        code, out = self.script("write")
        self.assertEqual(code, 1, out)
        self.assertIn("stage build, reviewer-agent: 1 start record(s), 0 agent record(s)", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, "run-summary.md")))

    def test_a_reviewer_that_saved_no_findings_file_stops_the_build_stage(self):
        where = self.reviewer_begun_after_a_build()
        code, out = self.script("end", *where, "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 2, out)
        self.assertIn("cannot read", out)
        self.assertEqual([e["agent"] for e in self.events() if e["kind"] == "agent"], ["implementer-agent"])
        self.assert_build_cannot_pass()

    def test_an_empty_findings_file_stops_the_build_stage(self):
        where = self.reviewer_begun_after_a_build()
        write(self.handoff, "findings-review.md", "")
        code, out = self.script("end", *where, "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 1, out)
        self.assertIn("does not end with the line 'findings: N blocking, M non-blocking'", out)
        self.assertIn("end: REFUSED, nothing recorded for build reviewer-agent T01", out)
        self.assertEqual([e["agent"] for e in self.events() if e["kind"] == "agent"], ["implementer-agent"])
        self.assert_build_cannot_pass()

    def test_a_return_without_the_findings_file_begin_named_stops_the_build_stage(self):
        where = self.reviewer_begun_after_a_build()
        for command in (("end", *where), ("end", *where, "--blocking", "0", "--non-blocking", "0"),
                        ("record", "agent", *where, "--blocking", "0", "--non-blocking", "0")):
            code, out = self.script(*command)
            self.assertEqual(code, 1, f"{command} {out}")
            self.assertIn("REFUSED, nothing recorded for build reviewer-agent T01; its begin named "
                          ".run/handoff/T01/findings-review.md", out)
        self.assertEqual([e["agent"] for e in self.events() if e["kind"] == "agent"], ["implementer-agent"])
        self.assert_build_cannot_pass()

    def test_the_same_return_with_the_findings_file_begin_named_takes_its_counts_from_the_file(self):
        where = self.reviewer_begun_after_a_build()
        write(self.handoff, "findings-review.md", self.REPLY)
        code, out = self.script("end", *where, "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 0, out)
        event = self.events()[-1]
        self.assertEqual((event["kind"], event["agent"], event["blocking"], event["non_blocking"]),
                         ("agent", "reviewer-agent", 1, 1))

    def test_a_return_with_its_task_dropped_or_changed_cannot_close_the_start_that_named_a_file(self):
        where = self.reviewer_begun_after_a_build()[:4]
        counts = ("--blocking", "0", "--non-blocking", "0")
        for extra in ((), counts, ("--task", "t01"), ("--task", "T01 "), ("--task", "T1"), ("--task", ""),
                      ("--task", "T01", "--task", "T02")):
            code, out = self.script("end", *where, *extra)
            self.assertEqual(code, 1, f"end {extra} {out}")
            self.assertIn("its begin named .run/handoff/T01/findings-review.md", out)
        for extra in ((), counts, ("--task", "T02", *counts)):
            code, out = self.script("record", "agent", *where, *extra)
            self.assertEqual(code, 1, f"record agent {extra} {out}")
        self.assertEqual([e["agent"] for e in self.events() if e["kind"] == "agent"], ["implementer-agent"])
        self.assert_build_cannot_pass()

    def summary_ready(self):
        """Give the spec folder what write needs besides the run log: spec.md and the build stage record."""
        write(self.spec_dir, "spec.md", "# Spec\n")
        self.script("record", "stage", "--stage", "build")

    def test_write_refuses_a_start_whose_findings_file_no_return_read_even_when_the_counts_balance(self):
        self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--blocking", "0",
                    "--non-blocking", "0")
        self.reviewer_begun_after_a_build()
        self.summary_ready()
        code, out = self.script("write")
        self.assertEqual(code, 1, out)
        self.assertIn("- stage build, reviewer-agent T01: begin named .run/handoff/T01/findings-review.md, "
                      "and no return read it", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, "run-summary.md")))

    def test_two_open_starts_of_one_task_each_end_their_own_way_in_any_order(self):
        where = ("--stage", "build", "--agent", "reviewer-agent", "--task", "T01")
        for file_start_first in (True, False):
            for file_end_first in (True, False):
                self.setUp()
                with_file = ("end", *where, "--findings-file", self.file("findings-review.md"))
                self.script("begin", "--stage", "build", "--agent", "implementer-agent", "--task", "T01")
                self.script("end", "--stage", "build", "--agent", "implementer-agent", "--task", "T01")
                starts = [lambda: self.given("findings-review.md"), lambda: self.script("begin", *where)]
                for start in starts if file_start_first else starts[::-1]:
                    start()
                write(self.handoff, "findings-review.md", self.CLEAN)
                ends = [with_file, ("end", *where)]
                for command in ends if file_end_first else ends[::-1]:
                    self.assertEqual(self.script(*command)[0], 0, (file_start_first, file_end_first, command))
                self.assertEqual(self.script(*with_file)[0], 2)
                self.script("record", "task", "--task", "T01", "--path", "small", "--declared", "1", "--actual", "1")
                self.summary_ready()
                code, out = self.script("write")
                self.assertEqual(code, 0, f"{(file_start_first, file_end_first)} {out}")

    def test_a_cancel_closes_the_oldest_open_start_of_its_own_task(self):
        reviewer = ("--stage", "build", "--agent", "reviewer-agent")
        self.given("findings-review.md")
        self.script("begin", *reviewer, "--task", "T02")
        self.assertEqual(self.script("record", "cancelled", *reviewer, "--task", "T02")[0], 0)
        code, out = self.script("end", *reviewer, "--task", "T01")
        self.assertEqual(code, 1, out)
        self.setUp()
        self.script("begin", *reviewer, "--task", "T01")
        self.given("findings-review.md")
        self.assertEqual(self.script("record", "cancelled", *reviewer, "--task", "T01")[0], 0)
        code, out = self.script("end", *reviewer, "--task", "T01")
        self.assertEqual(code, 1, out)
        write(self.handoff, "findings-review.md", self.CLEAN)
        code, out = self.script("end", *reviewer, "--task", "T01", "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 0, out)

    def test_an_agent_begun_without_a_findings_file_still_ends_with_counts_or_none(self):
        where = ("--stage", "build", "--agent", "reviewer-agent", "--task", "T01")
        self.given("findings-review.md")
        self.assertEqual(self.script("record", "cancelled", *where)[0], 0)
        for command in (("end", *where, "--blocking", "2", "--non-blocking", "0"), ("end", *where),
                        ("record", "agent", *where, "--blocking", "0", "--non-blocking", "0")):
            self.script("begin", *where)
            code, out = self.script(*command)
            self.assertEqual(code, 0, f"{command} {out}")
        self.assertEqual([e.get("blocking") for e in self.events() if e["kind"] == "agent"], [2, None, 0])

    REVIEWER = ("--stage", "build", "--agent", "reviewer-agent")

    def two_tasks_begun(self, second_names_file=False):
        """Begin the reviewer of T01 naming a findings file, then of T02 naming one or none; return both files."""
        files = [self.file("findings-review.md"),
                 os.path.join(self.spec_dir, ".run", "handoff", "T02", "findings-review.md")]
        self.script("begin", *self.REVIEWER, "--task", "T01", "--findings-file", files[0])
        self.script("begin", *self.REVIEWER, "--task", "T02", *(("--findings-file", files[1]) if second_names_file else ()))
        return files

    def test_end_with_a_file_needs_the_file_begin_named_for_that_task_not_another_tasks(self):
        first, second = self.two_tasks_begun(second_names_file=True)
        for task, other in (("T02", first), ("T01", second)):
            code, out = self.script("end", *self.REVIEWER, "--task", task, "--findings-file", other)
            self.assertEqual(code, 2, out)
            self.assertIn("is not the file begin named for", out)
        self.assertEqual([e for e in self.events() if e["kind"] == "agent"], [])
        for task, file in (("T02", second), ("T01", first)):
            write(os.path.dirname(file), "findings-review.md", self.CLEAN)
            self.assertEqual(self.script("end", *self.REVIEWER, "--task", task, "--findings-file", file)[0], 0)
        self.assertEqual([e["task"] for e in self.events() if e["kind"] == "agent"], ["T02", "T01"])

    def test_a_return_that_read_no_file_closes_a_start_of_another_task_that_named_none(self):
        self.two_tasks_begun()
        for task in ("T03", "T02"):
            code, out = self.script("end", *self.REVIEWER, "--task", task)
            self.assertEqual(code, 0, f"{task} {out}")
            self.script("begin", *self.REVIEWER, "--task", "T02")
        self.assertEqual([e["task"] for e in self.events() if e["kind"] == "agent"], ["T03", "T02"])

    def test_a_return_of_the_task_that_named_a_file_is_refused_while_another_task_has_a_start_with_none(self):
        self.two_tasks_begun()
        for command in ("end", "record agent"):
            code, out = self.script(*command.split(), *self.REVIEWER, "--task", "T01")
            self.assertEqual(code, 1, f"{command} {out}")
            self.assertIn("its begin named .run/handoff/T01/findings-review.md", out)
        self.assertEqual(self.script("end", *self.REVIEWER, "--task", "T02")[0], 0)
        self.assertEqual(self.script("end", *self.REVIEWER, "--task", "T01")[0], 1)

    def test_a_return_of_a_task_that_began_nothing_is_refused_when_every_open_start_named_a_file(self):
        self.two_tasks_begun(second_names_file=True)
        for command in ("end", "record agent"):
            code, out = self.script(*command.split(), *self.REVIEWER, "--task", "T03")
            self.assertEqual(code, 1, f"{command} {out}")
            self.assertIn("its begin named", out)
        self.assertEqual([e for e in self.events() if e["kind"] == "agent"], [])

    def test_a_second_begin_cannot_name_a_findings_file_an_open_start_already_names(self):
        self.given("findings-review.md")
        code, out = self.given("findings-review.md")
        self.assertEqual(code, 2, out)
        self.assertIn("already named by an open start", out)
        write(self.handoff, "findings-review.md", self.CLEAN)
        where = (*self.REVIEWER, "--task", "T01", "--findings-file", self.file("findings-review.md"))
        self.assertEqual(self.script("end", *where)[0], 0)
        self.assertEqual(self.script("end", *where)[0], 2)
        self.assertEqual(len([e for e in self.events() if e["kind"] == "start"]), 1)

    def test_the_begin_refusal_names_the_recorded_file_and_the_cancel_command_to_run(self):
        self.given("findings-review.md")
        spelled = os.path.join(self.handoff, "..", "T01", "findings-review.md")
        code, out = self.script("begin", *self.REVIEWER, "--task", "T01", "--findings-file", spelled)
        self.assertEqual(code, 2, out)
        self.assertIn(f"{spelled} (recorded as .run/handoff/T01/findings-review.md)", out)
        self.assertIn("run: collect_run_summary.py record", out)
        self.assertIn("cancelled --stage build --agent reviewer-agent --task T01", out)

    def test_a_crashed_reviewer_is_cancelled_with_the_printed_command_and_the_rerun_begin_succeeds(self):
        self.given("findings-review.md")
        code, out = self.given("findings-review.md")
        self.assertEqual(code, 2, out)
        command = out.split("run: collect_run_summary.py ", 1)[1].split()
        self.assertEqual(self.script(command[0], *command[1:][1:])[0], 0)
        self.assertEqual(self.given("findings-review.md")[0], 0)

    def test_the_refusal_holds_across_agents_and_across_tasks(self):
        self.given("findings-review.md")
        for extra in (("--agent", "verifier-agent"), ("--task", "T02"), ("--stage", "plan")):
            code, out = self.given("findings-review.md", **{extra[0][2:]: extra[1]})
            self.assertEqual(code, 2, f"{extra} {out}")
            self.assertIn("already named by an open start", out)
        self.assertEqual(len([e for e in self.events() if e["kind"] == "start"]), 1)

    def test_a_return_that_read_no_file_of_a_third_task_needs_the_other_tasks_file_less_start_to_pass(self):
        self.two_tasks_begun()
        self.assertEqual(self.script("end", *self.REVIEWER, "--task", "T03")[0], 0)
        self.assertEqual(self.script("end", *self.REVIEWER, "--task", "T03")[0], 1)

    def test_a_cancelled_start_frees_its_findings_file_name_for_the_next_begin(self):
        self.given("findings-review.md")
        self.assertEqual(self.script("record", "cancelled", *self.REVIEWER, "--task", "T01")[0], 0)
        self.assertEqual(self.given("findings-review.md")[0], 0)

    def test_end_takes_a_file_or_counts_but_not_both(self):
        write(self.handoff, "findings-review.md", self.REPLY)
        code, _ = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--blocking", "1",
                              "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 2)
        self.assertEqual(self.script("end", "--stage", "verify", "--agent", "verifier-agent", "--blocking", "0",
                                     "--non-blocking", "2")[0], 0)
        self.assertEqual(self.events()[0]["non_blocking"], 2)

    def test_end_amend_marks_the_latest_return_of_that_agent_as_a_wrong_report(self):
        for _ in range(2):
            self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--tokens", "5")
        self.script("end", "--stage", "build", "--agent", "builder-agent", "--task", "T01")
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--amend",
                                "--wrong-report")
        self.assertEqual(code, 0, out)
        self.assertEqual([e.get("wrong_report", False) for e in self.events()], [False, True, False])
        self.assertEqual(len(self.events()), 3)

    def test_end_amend_needs_the_wrong_report_flag_and_a_return_to_amend(self):
        self.assertEqual(self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--amend")[0], 2)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--amend", "--wrong-report")
        self.assertEqual(code, 1, out)
        self.assertIn("no recorded return", out)

    def given(self, name, **extra):
        """Run begin as the orchestrator does, naming the one findings file the agent may save."""
        options = {"stage": "build", "agent": "reviewer-agent", "task": "T01", **extra}
        flags = [part for key, value in options.items() for part in (f"--{key}", value)]
        return self.script("begin", *flags, "--findings-file", self.file(name))

    def test_begin_with_a_findings_file_records_the_path_and_never_the_budget_flags(self):
        code, out = self.given("findings-review.md", tokens="5000", runs="9")
        self.assertEqual(code, 0, out)
        event = self.events()[0]
        self.assertEqual(event["findings_file"], ".run/handoff/T01/findings-review.md")
        self.assertNotIn("tokens", event)

    def test_begin_refuses_a_findings_file_that_exists_or_is_not_a_findings_path(self):
        write(self.handoff, "findings-review.md", self.REPLY)
        code, out = self.given("findings-review.md")
        self.assertEqual(code, 2, out)
        self.assertIn("never overwritten", out)
        code, out = self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--findings-file",
                                os.path.join(self.spec_dir, "spec.md"))
        self.assertEqual(code, 2, out)
        self.assertEqual(self.events(), [])

    def test_end_does_not_copy_the_findings_path_onto_the_return(self):
        self.given("findings-review.md")
        write(self.handoff, "findings-review.md", self.REPLY)
        self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--findings-file",
                    self.file("findings-review.md"))
        self.assertNotIn("findings_file", self.events()[1])

    def test_save_findings_writes_the_reply_unchanged_and_prints_one_line_and_records_nothing(self):
        self.given("findings-review.md")
        code, out = self.script("save-findings", self.file("findings-review.md"), stdin=self.REPLY)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip().splitlines(), [
            f"save-findings: saved {self.file('findings-review.md')}: findings: 1 blocking, 1 non-blocking"])
        with open(self.file("findings-review.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), self.REPLY)
        self.assertEqual([event["kind"] for event in self.events()], ["start"])

    def test_save_findings_takes_no_agent_stage_task_or_report_options(self):
        self.given("findings-review.md")
        for flag in (("--agent", "builder-agent"), ("--stage", "build"), ("--task", "T09"), ("--wrong-report",),
                     ("--tokens", "5"), ("--model", "x")):
            code, out = self.script("save-findings", self.file("findings-review.md"), *flag, stdin=self.REPLY)
            self.assertEqual(code, 2, f"{flag} {out}")
        self.assertFalse(os.path.exists(self.file("findings-review.md")))
        self.assertEqual([event["kind"] for event in self.events()], ["start"])

    def test_save_findings_refuses_every_path_the_orchestrator_did_not_give(self):
        self.given("findings-review.md")
        for name in ("findings-review-round2.md", "findings-security.md"):
            code, out = self.script("save-findings", self.file(name), stdin=self.CLEAN)
            self.assertEqual(code, 1, out)
            self.assertIn("not a path the orchestrator gave", out)
            self.assertFalse(os.path.exists(self.file(name)))
        other = os.path.join(self.spec_dir, ".run", "handoff", "T02", "findings-review.md")
        self.assertEqual(self.script("save-findings", other, stdin=self.CLEAN)[0], 1)
        self.assertFalse(os.path.exists(other))

    def test_save_findings_in_another_spec_folder_is_refused(self):
        self.given("findings-review.md")
        elsewhere = os.path.join(os.path.dirname(self.spec_dir), "002-other")
        os.makedirs(elsewhere)
        target = os.path.join(elsewhere, ".run", "handoff", "T01", "findings-review.md")
        code, out, _ = run_script("collect_run_summary.py", "save-findings", elsewhere, target, stdin=self.CLEAN)
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.exists(target))

    def test_save_findings_refuses_a_count_mismatch_and_writes_nothing(self):
        self.given("findings-review.md")
        reply = self.REPLY.replace("findings: 1 blocking, 1", "findings: 1 blocking, 3")
        code, out = self.script("save-findings", self.file("findings-review.md"), stdin=reply)
        self.assertEqual(code, 1)
        self.assertIn("findings: REFUSED", out)
        self.assertIn("nothing written", out)
        self.assertFalse(os.path.exists(self.file("findings-review.md")))
        code, out = self.script("save-findings", self.file("findings-review.md"), stdin="")
        self.assertEqual(code, 1)

    def test_save_findings_refuses_a_hidden_blocking_finding_and_writes_nothing(self):
        self.given("findings-review.md")
        code, out = self.script("save-findings", self.file("findings-review.md"),
                                stdin="## Blocking\nexec of user input\nfindings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(code, 1, out)
        self.assertIn("line 1 is not a finding row", out)
        self.assertFalse(os.path.exists(self.file("findings-review.md")))

    def test_save_findings_never_overwrites_an_earlier_rounds_file_or_one_made_after_begin(self):
        self.given("findings-review.md")
        self.assertEqual(self.script("save-findings", self.file("findings-review.md"), stdin=self.REPLY)[0], 0)
        code, out = self.script("save-findings", self.file("findings-review.md"), stdin=self.CLEAN)
        self.assertEqual(code, 1)
        self.assertIn("never overwritten", out)
        with open(self.file("findings-review.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), self.REPLY)
        self.given("findings-review-round2.md")
        write(self.handoff, "findings-review-round2.md", self.REPLY)
        self.assertEqual(self.script("save-findings", self.file("findings-review-round2.md"), stdin=self.CLEAN)[0], 1)
        os.remove(self.file("findings-review-round2.md"))
        self.assertEqual(self.script("save-findings", self.file("findings-review-round2.md"), stdin=self.CLEAN)[0], 0)

    def test_save_findings_writes_only_findings_files_under_the_spec_folders_handoff(self):
        for target in (os.path.join(self.spec_dir, "spec.md"), os.path.join(self.handoff, "notes.md"),
                       os.path.join(self.handoff, "..", "..", "findings-x.md"),
                       os.path.join(os.path.dirname(self.spec_dir), "findings-x.md"),
                       os.path.join(self.spec_dir, ".run", "handoff-other", "findings-x.md")):
            code, out = self.script("save-findings", target, stdin=self.CLEAN)
            self.assertEqual(code, 2, target + out)
            self.assertIn("save-findings writes only findings-*.md", out)
        self.assertEqual(os.listdir(self.spec_dir), [])

    def test_the_findings_check_by_itself_is_unchanged(self):
        write(self.handoff, "findings-review.md", self.REPLY)
        code, out, _ = run_script("collect_run_summary.py", "findings", self.file("findings-review.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("1 blocking and 1 non-blocking", out)


class Progress(RepoCase):
    """progress: .run/progress.md rendered from the run log and git."""

    def setUp(self):
        """Create a production repo, a spec folder with a plan of two tasks, and a run log."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "007-export")
        write(self.spec_dir, "plan.md", PLAN_WITH_TASKS)
        self.git("checkout", "-q", "-b", "loop/007-export")

    def progress(self, *args):
        """Render progress.md in the production repo; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", "progress", self.spec_dir, "--repo", self.repo, *args)
        return code, out + err

    def text(self):
        """Return the rendered progress.md."""
        with open(os.path.join(self.spec_dir, ".run", "progress.md"), encoding="utf-8") as handle:
            return handle.read()

    def record(self, kind, *args):
        """Record one event in the run log."""
        self.assertEqual(run_script("collect_run_summary.py", "record", self.spec_dir, kind, *args)[0], 0)

    def row(self, task):
        """Return the cells of a task's row."""
        line = next(line for line in self.text().splitlines() if line.startswith(f"| {task} |"))
        return [cell.strip() for cell in line.strip("|").split("|")]

    def test_it_renders_the_template_from_git_and_the_plan_and_prints_one_line(self):
        code, out = self.progress("--stage", "plan")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.strip().splitlines()), 1)
        self.assertIn("stage plan, 0 of 2 task(s) done", out)
        text = self.text()
        head = self.git("rev-parse", "--short=7", "HEAD")
        self.assertIn("# Progress 007", text)
        self.assertIn(f"· Branch: loop/007-export · Head commit: {head} · Pushed: no", text)
        self.assertIn("- Stage: plan · State: running · Build↔verify cycle: 0 of 2", text)
        self.assertIn("- Verification: none · Pull request: none · Merge policy: not decided", text)
        self.assertIn("- In progress: nothing", text)
        self.assertEqual(self.row("T01"), ["T01", "none", "small", "not-started", "", "", ""])
        self.assertEqual(self.row("T02"), ["T02", "T01", "full", "not-started", "", "", ""])

    def test_a_committed_task_in_the_run_log_is_done_with_its_commits_and_rounds(self):
        self.record("fix-round", "--stage", "build", "--task", "T01")
        self.record("task", "--task", "T01", "--path", "small", "--declared", "2", "--actual", "2", "--commit", "a1b2c3d")
        self.progress("--stage", "build")
        self.assertEqual(self.row("T01"), ["T01", "none", "small", "done", "a1b2c3d", "1", ""])
        self.assertEqual(self.row("T02")[3], "not-started")

    def test_what_a_call_does_not_name_is_kept_from_the_last_file(self):
        self.progress("--stage", "build", "--pr", "12", "--merge-policy", "pr-only: no branch protection",
                      "--in-progress", "pushing", "--task", "T02", "--state", "in-progress", "--note", "slow")
        self.progress("--task", "T01", "--state", "failed")
        text = self.text()
        self.assertIn("Stage: build", text)
        self.assertIn("Pull request: 12 · Merge policy: pr-only: no branch protection", text)
        self.assertIn("- In progress: pushing", text)
        self.assertEqual(self.row("T02")[3:], ["in-progress", "", "", "slow"])
        self.assertEqual(self.row("T01")[3], "failed")
        self.progress("--in-progress", "nothing", "--verification", "current")
        self.assertIn("- In progress: nothing", self.text())
        self.assertIn(f"Verification: current for commit {self.git('rev-parse', '--short=7', 'HEAD')}", self.text())

    def test_stale_keeps_the_commit_that_was_verified(self):
        self.progress("--stage", "verify", "--verification", "current")
        verified = self.git("rev-parse", "--short=7", "HEAD")
        write(self.repo, "a.txt", "x\n")
        self.commit("more")
        self.progress("--verification", "stale")
        self.assertIn(f"Verification: stale for commit {verified}", self.text())

    def test_the_first_call_needs_a_stage_and_a_state_needs_a_task(self):
        self.assertEqual(self.progress()[0], 2)
        self.assertEqual(self.progress("--stage", "plan", "--state", "done")[0], 2)
        self.assertEqual(self.progress("--stage", "plan", "--task", "T01", "--state", "finished")[0], 2)

    def test_compare_says_what_differs_from_git_and_writes_nothing(self):
        self.assertEqual(self.progress("--compare")[0], 1)
        self.progress("--stage", "build")
        code, out = self.progress("--compare")
        self.assertEqual(code, 0, out)
        self.assertIn("matches the repo", out)
        write(self.repo, "a.txt", "x\n")
        self.commit("more")
        before = self.text()
        code, out = self.progress("--compare")
        self.assertEqual(code, 1)
        self.assertIn("head commit: progress.md says", out)
        self.assertEqual(self.text(), before)
        self.git("checkout", "-q", "-b", "loop/007-other")
        self.assertIn("branch: progress.md says loop/007-export, the repo has loop/007-other", self.progress("--compare")[1])

    def bad_run(self, text, task="T01"):
        """Record a failing check's fingerprint for a task, as the build skill does before a fix round."""
        return run_script("collect_run_summary.py", "fingerprint", self.spec_dir, "--task", task, stdin=text)[0]

    def ruled_out(self):
        """Return the lines of the Ruled out: block in the rendered file."""
        return self.text().split("\nRuled out:\n", 1)[1].splitlines()

    def round_(self, task="T01"):
        """Record one fix round of a task."""
        self.record("fix-round", "--stage", "build", "--task", task)

    def test_an_ordinary_run_renders_an_empty_ruled_out_block_and_resume_prints_nothing_more(self):
        self.progress("--stage", "build")
        self.assertEqual(self.ruled_out(), ["none"])
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.round_()
        self.bad_run("FAIL test_a\nAssertionError: 3 != 4\n")
        self.progress("--task", "T01", "--state", "in-progress")
        self.assertEqual(self.ruled_out(), ["none"])
        code, out = self.progress("--compare")
        self.assertEqual((code, len(out.strip().splitlines())), (0, 1))
        self.assertNotIn("Ruled out", out)

    def test_a_dead_end_the_orchestrator_names_is_written_with_its_task_fingerprint_and_reason(self):
        self.progress("--stage", "build")
        self.assertEqual(self.progress("--task", "T02", "--ruled-out", "cache the parse\n in a module global:  breaks "
                                       "reruns", "--fingerprint", "0123456789abcdef")[0], 0)
        self.assertEqual(self.ruled_out(), ["- T02 | 0123456789abcdef | cache the parse in a module global: breaks reruns"])
        self.progress("--task", "T01", "--ruled-out", "retry the call")
        self.assertEqual(self.ruled_out()[1], "- T01 | none | retry the call")

    def test_the_block_survives_a_rewrite_and_a_repeat_adds_no_second_line(self):
        self.progress("--stage", "build", "--task", "T01", "--ruled-out", "widen the lock")
        for args in (("--task", "T01", "--state", "failed"), ("--stage", "verify"), ("--pr", "9")):
            self.progress(*args)
        self.progress("--task", "T01", "--ruled-out", "widen the lock")
        self.assertEqual(self.ruled_out(), ["- T01 | none | widen the lock"])

    def test_the_same_failing_output_in_two_fix_rounds_running_adds_one_line(self):
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.progress("--stage", "build")
        self.assertEqual(self.ruled_out(), ["none"])
        self.round_()
        self.bad_run("FAIL test_a (3.2s)\nAssertionError: 1 != 2\n")
        self.round_()
        self.bad_run("FAIL test_a (1.1s)\nAssertionError: 1 != 2\n")
        self.progress("--stage", "build")
        self.progress("--stage", "build")
        lines = self.ruled_out()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"^- T01 \| [0-9a-f]{16} \| same failing output after a fix round$")

    def test_a_failure_that_changed_or_came_on_another_task_is_not_ruled_out(self):
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.bad_run("FAIL test_b\nAssertionError: 1 != 2\n", task="T02")
        self.round_()
        self.bad_run("FAIL test_c\nAssertionError: 5 != 6\n")
        self.round_()
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.round_("T02")
        self.bad_run("FAIL test_d\nAssertionError: 7 != 8\n", task="T02")
        self.progress("--stage", "build")
        self.assertEqual(self.ruled_out(), ["none"])

    def test_the_same_output_twice_in_one_round_is_not_a_repeat(self):
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.progress("--stage", "build")
        self.assertEqual(self.ruled_out(), ["none"])
        self.round_()
        self.bad_run("FAIL test_a\nAssertionError: 1 != 2\n")
        self.progress("--stage", "build")
        self.assertEqual(len(self.ruled_out()), 1)

    def test_control_and_bidi_characters_are_shown_as_escapes_in_the_file_and_the_resume_output(self):
        self.progress("--stage", "build")
        self.progress("--task", "T01", "--ruled-out", "x\x1b[31mRED \u202eevil\u200b\x85end")
        line = self.ruled_out()[0]
        self.assertEqual(line, "- T01 | none | x\\u001b[31mRED \\u202eevil\\u200b end")
        out = self.progress("--compare")[1]
        for bad in ("\x1b", "\u202e", "\u200b", "\x85"):
            self.assertNotIn(bad, self.text() + out)

    def test_a_hand_edited_line_that_does_not_parse_stays_through_a_rewrite_escaped(self):
        self.progress("--stage", "build", "--task", "T01", "--ruled-out", "keep me")
        path = os.path.join(self.spec_dir, ".run", "progress.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("- T02 | ABCDEF0123456789 | upper hex\n- T03 |  | \n- note\x1b[0m by hand\n")
        self.progress("--task", "T01", "--state", "failed")
        self.assertEqual(self.ruled_out(), ["- T01 | none | keep me", "- T02 | ABCDEF0123456789 | upper hex",
                                            "- T03 |  | ", "- note\\u001b[0m by hand"])

    def test_parallel_dead_ends_all_land(self):
        self.progress("--stage", "build")
        procs = [subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "progress",
                                   self.spec_dir, "--repo", self.repo, "--task", "T01", "--ruled-out", f"approach {n}"],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(16)]
        self.assertEqual([proc.wait() for proc in procs], [0] * 16)
        for proc in procs:
            proc.stdout.close()
            proc.stderr.close()
        self.assertEqual(sorted(self.ruled_out()), sorted(f"- T01 | none | approach {n}" for n in range(16)))

    def test_resume_prints_only_the_last_lines_of_a_long_block(self):
        self.progress("--stage", "build")
        path = os.path.join(self.spec_dir, ".run", "progress.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("".join(f"- T01 | none | approach {n}\n" for n in range(120)))
        code, out = self.progress("--compare")
        self.assertEqual(code, 0, out)
        self.assertIn("70 earlier lines in", out)
        self.assertIn("approach 119", out)
        self.assertNotIn("approach 69\n", out)
        self.assertLess(len(out.splitlines()), 60)

    def test_resume_prints_the_block_and_keeps_its_exit_code(self):
        self.progress("--stage", "build", "--task", "T02", "--ruled-out", "inline the helper")
        code, out = self.progress("--compare")
        self.assertEqual(code, 0, out)
        self.assertIn("Ruled out: (1)", out)
        self.assertIn("- T02 | none | inline the helper", out)
        write(self.repo, "a.txt", "x\n")
        self.commit("more")
        code, out = self.progress("--compare")
        self.assertEqual(code, 1)
        self.assertIn("- T02 | none | inline the helper", out)

    def test_a_reason_cannot_pass_for_a_header_field_or_a_table_row(self):
        self.progress("--stage", "build")
        self.progress("--task", "T01", "--ruled-out", "x · Branch: loop/other · Head commit: 1234567 | T02 | done")
        code, out = self.progress("--compare")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.row("T02")[3], "not-started")

    def test_a_file_from_before_the_block_gets_one_on_the_next_rewrite(self):
        self.progress("--stage", "build")
        path = os.path.join(self.spec_dir, ".run", "progress.md")
        with open(path, encoding="utf-8") as handle:
            old = handle.read().split("\nRuled out:\n")[0].rstrip("\n") + "\n"
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(old)
        self.assertEqual(self.progress("--compare")[0], 0)
        self.assertEqual(self.progress("--task", "T01", "--state", "failed")[0], 0)
        self.assertEqual(self.ruled_out(), ["none"])

    def test_a_dead_end_needs_a_task_a_reason_and_a_real_fingerprint(self):
        self.progress("--stage", "build")
        self.assertEqual(self.progress("--ruled-out", "retry")[0], 2)
        self.assertEqual(self.progress("--task", "T01", "--ruled-out", "  ")[0], 2)
        self.assertEqual(self.progress("--task", "bad", "--ruled-out", "retry")[0], 2)
        self.assertEqual(self.progress("--task", "T01", "--ruled-out", "retry", "--fingerprint", "xyz")[0], 2)
        self.assertEqual(self.progress("--task", "T01", "--fingerprint", "0123456789abcdef")[0], 2)
        self.assertEqual(self.ruled_out(), ["none"])


PLAN_WITH_TASKS = """# Plan 007: Export

## Tasks
### T01: first
- Requirements: R1 · Approach sections: [2.1] · After: [none]
- Sizing: files [1: a.py] · module [x] · public interface [no] → small

### T02: second
- Requirements: R2 · Approach sections: [2.2] · After: [T01]
- Sizing: files [9: a.py] · module [x] · public interface [yes] → full
"""


if __name__ == "__main__":
    unittest.main()


class Fingerprint(unittest.TestCase):
    """collect_run_summary.py fingerprint."""

    def setUp(self):
        """Create an empty spec folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")

    def fingerprint(self, text, task="T01"):
        """Run the fingerprint command with failing output on stdin."""
        return run_script("collect_run_summary.py", "fingerprint", self.spec_dir, "--task", task, stdin=text)

    def test_the_same_failure_twice_exits_1_and_a_changed_one_exits_0(self):
        first = "FAIL test_a (1.2s)\nAssertionError: 3 != 4\n"
        self.assertEqual(self.fingerprint(first)[0], 0)
        code, out, _ = self.fingerprint("FAIL test_a (9.9s)\nAssertionError: 3 != 4\n")
        self.assertEqual(code, 1)
        self.assertIn("REPEATED", out)
        self.assertEqual(self.fingerprint("FAIL test_b\nAssertionError: 1 != 2\n")[0], 0)

    def test_times_and_temp_paths_do_not_change_the_fingerprint(self):
        one = "2026-11-24 10:00:01 ERROR in /tmp/tmpab12/x.py 12ms"
        two = "2026-11-25 11:30:59 ERROR in /tmp/tmpzz99/x.py 340ms"
        self.assertEqual(self.fingerprint(one)[0], 0)
        self.assertEqual(self.fingerprint(two)[0], 1)

    def test_another_task_has_its_own_history(self):
        self.fingerprint("FAIL x")
        self.assertEqual(self.fingerprint("FAIL x", task="T02")[0], 0)

    def test_every_failing_line_counts_not_only_the_first_30(self):
        head = "".join(f"FAIL case{n}\n" for n in range(30))
        self.assertEqual(self.fingerprint(head + "FAIL tail_a\n")[0], 0)
        self.assertEqual(self.fingerprint(head + "FAIL tail_b\n")[0], 0)

    def test_plain_numbers_are_not_masked_as_hashes(self):
        self.assertEqual(self.fingerprint("FAIL id 1234567\n")[0], 0)
        self.assertEqual(self.fingerprint("FAIL id 7654321\n")[0], 0)
        self.assertEqual(self.fingerprint("FAIL commit deadbee1\n")[0], 0)
        self.assertEqual(self.fingerprint("FAIL commit 0badf00d\n")[0], 1)

    def test_empty_output_is_refused(self):
        self.assertNotEqual(self.fingerprint("")[0], 0)


class RedAndTriage(unittest.TestCase):
    """collect_run_summary.py red records and the branch triage line."""

    setUp = CollectRunSummary.setUp
    record = CollectRunSummary.record
    ran = CollectRunSummary.ran
    summary = CollectRunSummary.summary

    def triage(self, rolled, verdicts):
        """Write the roll-up and the verdict files and run triage."""
        write(self.spec_dir, ".run/handoff/branch/non-blocking.md", rolled)
        write(self.spec_dir, ".run/handoff/branch/triage.md", verdicts)
        return run_script("collect_run_summary.py", "triage", self.spec_dir)

    def test_red_is_recorded_and_printed(self):
        self.record("red", "--task", "T01", "--test", "tests/t.py: test_empty", "--output", "FAIL: test_empty 0 != 1")
        code, out, _ = run_script("collect_run_summary.py", "red-runs", self.spec_dir)
        self.assertEqual(code, 0)
        self.assertIn("T01 | tests/t.py: test_empty | FAIL: test_empty 0 != 1", out)

    def test_red_without_a_failure_is_refused(self):
        for output in ("ok", "FAIL a\nFAIL b"):
            code, _, _ = run_script("collect_run_summary.py", "record", self.spec_dir, "red", "--task", "T01",
                                    "--test", "t", "--output", output)
            self.assertNotEqual(code, 0, output)

    def red(self, test, output):
        """Run record red for a test and one output line; return the exit code and stderr."""
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "red", "--task", "T01",
                                  "--test", test, "--output", output)
        return code, err

    def test_red_must_name_the_test(self):
        self.assertNotEqual(self.red("tests/t.py::test_empty", "FAILED tests/t.py::test_other - assert 0")[0], 0)
        self.assertNotEqual(self.red("tests/t.py::test_empty", "AssertionError: unrelated line")[0], 0)
        self.assertNotEqual(self.red("tests/t.py::test_empty", "FAIL: test_empty_more (t.T) AssertionError")[0], 0)

    def test_red_name_parsing(self):
        sys.path.insert(0, SCRIPTS)
        from collect_run_summary import test_name
        for test, name in (("tests/t.py::Cls::test_a", "test_a"), ("tests/t.py: test_a", "test_a"),
                           ("tests.t.Cls.test_a", "test_a"), ("tests/t.py::test_a[x.y-1]", "test_a"),
                           ("t.py test_a ", "test_a")):
            self.assertEqual(test_name(test), name, test)
        for test, output in (("tests/t.py::Cls::test_a", "FAILED tests/t.py::Cls::test_a - assert 1 == 2"),
                             ("tests.t.Cls.test_a", "FAIL: test_a (tests.t.Cls) AssertionError")):
            self.assertEqual(self.red(test, output)[0], 0, test)

    def test_red_needs_the_whole_test_name_not_a_bare_word_or_an_extension(self):
        code, err = self.red("tests/test_report.py", "FAILED tests/test_report.py::test_other - py assert 0")
        self.assertNotEqual(code, 0)
        self.assertIn("names a file, not a test", err)
        code, err = self.red("tests/t.py::TestRun::report", "AssertionError: report is empty")
        self.assertNotEqual(code, 0)
        self.assertIn("must carry the whole test name", err)
        self.assertEqual(self.red("tests/t.py::TestRun::report", "FAILED tests/t.py::TestRun::report - assert 0")[0], 0)

    def test_red_setup_failure_in_other_languages_is_refused(self):
        for output in ("error[E0432]: unresolved import test_a", "Cannot find module 'x' test_a failed",
                       "test_a: command not found, failed", "test_a FAILED: could not compile `x`",
                       "undefined: test_a (build failed)", "test_a error TS2304: Cannot find name"):
            code, err = self.red("tests/t.py::test_a", output)
            self.assertNotEqual(code, 0, output)
            self.assertIn("setup failure", err)

    def test_red_setup_failure_is_refused(self):
        for output in ("ERROR: test_a ImportError: cannot import name x", "test_a ModuleNotFoundError: no module y",
                       "test_a SyntaxError: invalid syntax", "test_a NameError: name z is not defined",
                       "test_a error: collected 0 items", "test_a failed: no tests ran in 0.01s"):
            code, err = self.red("tests/t.py::test_a", output)
            self.assertNotEqual(code, 0, output)
            self.assertIn("setup failure", err + "")

    def test_no_red_runs_is_exit_1(self):
        write(self.spec_dir, ".run/run-log.jsonl", "")
        self.assertEqual(run_script("collect_run_summary.py", "red-runs", self.spec_dir)[0], 1)

    def test_a_triage_verdict_is_the_roll_up_line_then_at_most_a_reason(self):
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--non-blocking", "1")
        for verdict in ("leave: non-blocking: a (the reviewer was wrong)", "leave: non-blocking: a || reason:",
                        "leave: non-blocking: a and a long extra", "leave: non-blocking: ab"):
            code, out, _ = self.triage("non-blocking: a\n", verdict + "\n")
            self.assertEqual(code, 1, verdict)
            self.assertIn("does not carry the roll-up line", out)
        code, out, _ = self.triage("non-blocking: a\n", "leave: non-blocking: a || reason: a style choice\n")
        self.assertEqual(code, 0, out)

    def test_a_red_line_that_reports_no_failure_is_refused(self):
        for output in ("test_foo PASSED (0 failed, 0 errors)", "test_foo passed, failures=0",
                       "test_foo: 0 failures, 0 errors", "Tests run: 1, Failures: 0, Errors: 0 test_foo",
                       "test_foo ok - no errors"):
            self.assertNotEqual(self.red("tests/t.py::test_foo", output)[0], 0, output)
        for output in ("FAILED tests/t.py::test_foo - assert 0 == 1", "test_foo ... FAIL: 1 failed", "test_foo AssertionError",
                       "Tests run: 1, Failures: 1, Errors: 0 test_foo"):
            self.assertEqual(self.red("tests/t.py::test_foo", output)[0], 0, output)

    def test_triage_counts_reach_the_summary(self):
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--non-blocking", "3")
        code, out, err = self.triage("non-blocking: a\nnon-blocking: b\nnon-blocking: c\n",
                                     "fix before merge: non-blocking: a\nleave: non-blocking: b\n"
                                     "Leave: non-blocking: c || reason: x\n")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Non-blocking findings: 3 returned · branch review verdicts on 3: 1 fix before merge, 2 leave",
                      self.summary())

    def test_no_triage_is_said_so(self):
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--non-blocking", "1")
        self.assertIn("branch review verdicts: none recorded", self.summary())

    def test_malformed_or_missing_verdict_records_nothing(self):
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--non-blocking", "2")
        for verdicts in ("fix before merge: a\nmaybe: b\n", "leave: a\n", "leave: a\nleave:\n"):
            code, out, _ = self.triage("non-blocking: a\nnon-blocking: b\n", verdicts)
            self.assertEqual(code, 1, verdicts)
            self.assertIn("REFUSED", out)
        self.assertIn("none recorded", self.summary())

    def test_verdict_paired_with_the_wrong_line_records_nothing(self):
        self.ran("--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--non-blocking", "2")
        code, out, _ = self.triage("non-blocking: a\nnon-blocking: b\n",
                                   "fix before merge: non-blocking: b\nleave: non-blocking: a\n")
        self.assertEqual(code, 1)
        self.assertIn("does not carry the roll-up line", out)
        self.assertIn("none recorded", self.summary())


class CutRecords(unittest.TestCase):
    """A run log or findings file cut short is repaired by a command, not by editing .run/ by hand."""

    REPLY, CLEAN = BeginEndAndSaveFindings.REPLY, BeginEndAndSaveFindings.CLEAN
    setUp, script, events, file, given = (BeginEndAndSaveFindings.setUp, BeginEndAndSaveFindings.script,
                                          BeginEndAndSaveFindings.events, BeginEndAndSaveFindings.file,
                                          BeginEndAndSaveFindings.given)
    CUT = '{"agent": "reviewer-agent", "kind": "sta'

    def log(self):
        """Return the run log's path."""
        return os.path.join(self.spec_dir, ".run", "run-log.jsonl")

    def read(self, path):
        """Return a file's text."""
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def logged(self, tail=""):
        """Begin one agent run, then add text to the end of the run log; return the log's text before it."""
        self.assertEqual(self.script("begin", "--stage", "build", "--agent", "builder-agent")[0], 0)
        before = self.read(self.log())
        with open(self.log(), "a", encoding="utf-8") as handle:
            handle.write(tail)
        return before

    def test_a_cut_last_line_is_dropped_by_repair_and_the_run_goes_on(self):
        before = self.logged(self.CUT)
        self.assertEqual(self.script("end", "--stage", "build", "--agent", "builder-agent")[0], 2)
        code, out = self.script("repair")
        self.assertEqual(code, 0, out)
        self.assertIn("dropped line 2", out)
        self.assertIn(f"{len(self.CUT)} bytes", out)
        self.assertIn("kept 1 event", out)
        self.assertEqual(self.read(self.log()), before + self.read(self.log())[len(before):])
        events = self.events()
        self.assertEqual([event["kind"] for event in events], ["start", "repair"])
        self.assertEqual((events[1]["line"], events[1]["dropped_bytes"]), (2, len(self.CUT)))
        self.assertEqual(events[1]["dropped_sha256"], hashlib.sha256(self.CUT.encode()).hexdigest())
        self.assertTrue(self.read(self.log()).startswith(before))
        self.assertEqual(self.script("end", "--stage", "build", "--agent", "builder-agent")[0], 0)

    def test_a_last_line_cut_inside_a_multibyte_character_is_dropped_too(self):
        before = self.logged()
        with open(self.log(), "ab") as handle:
            handle.write('{"agent": "caf\u00e9'.encode("utf-8")[:-1])
        code, out = self.script("end", "--stage", "build", "--agent", "builder-agent")
        self.assertEqual(code, 2)
        self.assertIn("'repair'", out)
        self.assertNotIn("Traceback", out)
        code, out = self.script("repair")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        self.assertTrue(self.read(self.log()).startswith(before))
        self.assertEqual([event["kind"] for event in self.events()], ["start", "repair"])

    def test_the_repair_event_cannot_be_written_by_record(self):
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "repair", "--stage", "build")
        self.assertEqual(code, 2)
        self.assertIn("invalid choice", err)

    def test_a_cut_log_error_names_repair_only_for_the_last_line(self):
        self.logged(self.CUT)
        code, out = self.script("end", "--stage", "build", "--agent", "builder-agent")
        self.assertEqual(code, 2)
        self.assertIn("line 2 is not an event", out)
        self.assertIn("'repair'", out)
        with open(self.log(), "a", encoding="utf-8") as handle:
            handle.write("\n" + json.dumps({"kind": "stage", "stage": "build"}) + "\n")
        out = self.script("end", "--stage", "build", "--agent", "builder-agent")[1]
        self.assertIn("line 2 is not an event", out)
        self.assertNotIn("'repair'", out)

    @unittest.skipUnless(resource is not None, "needs POSIX file-size limits")
    def test_a_record_cut_by_a_size_limit_leaves_a_log_repair_makes_whole(self):
        before = self.logged()
        uncut = subprocess.run([sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "record",
                                self.spec_dir, "stage", "--stage", "build"], capture_output=True, check=False)
        self.assertEqual(uncut.returncode, 0)
        added = len(self.read(self.log())) - len(before)
        with open(self.log(), "w", encoding="utf-8") as handle:
            handle.write(before)

        def cap():
            limit = len(before) + added // 2
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
        cut = subprocess.run([sys.executable, os.path.join(SCRIPTS, "collect_run_summary.py"), "record",
                              self.spec_dir, "stage", "--stage", "build"], capture_output=True, check=False,
                             preexec_fn=cap)
        self.assertNotEqual(cut.returncode, 0)
        self.assertNotEqual(self.read(self.log()), before)
        self.assertEqual(self.script("repair")[0], 0)
        self.assertTrue(self.read(self.log()).startswith(before))
        self.assertEqual(self.script("record", "stage", "--stage", "build")[0], 0)

    def test_repair_changes_nothing_in_a_whole_log(self):
        before = self.logged()
        code, out = self.script("repair")
        self.assertEqual((code, self.read(self.log())), (0, before))
        self.assertIn("whole; nothing to repair", out)
        self.assertEqual(self.script("repair")[0], 0)

    def test_repair_drops_nothing_when_the_bad_line_is_not_the_last(self):
        self.logged("not json\n" + json.dumps({"kind": "stage", "stage": "build"}) + "\n")
        before = self.read(self.log())
        code, out = self.script("repair")
        self.assertEqual((code, self.read(self.log())), (1, before))
        self.assertIn("REFUSED", out)
        self.assertIn("line 2", out)

    def test_repair_adds_the_line_end_a_whole_last_event_lacks(self):
        before = self.logged(json.dumps({"kind": "stage", "stage": "build"}))
        self.assertFalse(self.read(self.log()).endswith("\n"))
        code, out = self.script("repair")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.read(self.log()), before + json.dumps({"kind": "stage", "stage": "build"}) + "\n")
        self.assertIn("had no line end", out)

    def test_repair_without_a_log_says_so(self):
        code, out = self.script("repair")
        self.assertEqual(code, 0)
        self.assertIn("nothing to repair", out)
        self.assertFalse(os.path.exists(self.log()))

    def cut_findings(self, name="findings-review.md"):
        """Begin a run that named a findings file, and leave that file cut short."""
        self.given(name)
        write(self.handoff, name, "blocking: src/a.py:3 the loop never ends\nnon-blocking: src/a.py:9 a na")

    def test_end_takes_the_round2_file_save_findings_names_after_a_cut_one(self):
        self.cut_findings()
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review.md"))
        self.assertEqual(code, 1, out)
        self.assertIn("findings-review-round2.md", out)
        code, out = self.script("save-findings", self.file("findings-review.md"), stdin=self.REPLY)
        self.assertEqual(code, 1)
        self.assertIn("cut short", out)
        self.assertIn("findings-review-round2.md", out)
        code, out = self.script("save-findings", self.file("findings-review-round2.md"), stdin=self.REPLY)
        self.assertEqual(code, 0, out)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review-round2.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("findings: 1 blocking, 1 non-blocking", out)
        self.assertEqual([event["kind"] for event in self.events()], ["start", "agent"])
        self.assertEqual(self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                     "--findings-file", self.file("findings-review-round2.md"))[0], 2)

    def test_a_round2_file_is_refused_when_the_named_file_is_whole(self):
        self.given("findings-review.md")
        self.assertEqual(self.script("save-findings", self.file("findings-review.md"), stdin=self.REPLY)[0], 0)
        write(self.handoff, "findings-review-round2.md", self.REPLY)
        code, out = self.script("save-findings", self.file("findings-review-round2.md"), stdin=self.CLEAN)
        self.assertEqual(code, 1, out)
        self.assertIn("not a path the orchestrator gave", out)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review-round2.md"))
        self.assertEqual(code, 2, out)
        self.assertIn("not the file begin named", out)

    def test_a_round2_file_of_another_name_is_refused_after_a_cut_one(self):
        self.cut_findings()
        for name in ("findings-security-round2.md", "findings-review-round3x.md"):
            write(self.handoff, name, self.REPLY)
            code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                    "--findings-file", self.file(name))
            self.assertEqual(code, 2, out)
            self.assertEqual(self.script("save-findings", self.file(name), stdin=self.CLEAN)[0], 1)

    def test_a_later_round_cannot_hide_the_blocker_of_an_earlier_one(self):
        self.cut_findings()
        end = ("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--findings-file")
        self.assertEqual(self.script("save-findings", self.file("findings-review-round2.md"), stdin=self.REPLY)[0], 0)
        code, out = self.script("save-findings", self.file("findings-review-round3.md"), stdin=self.CLEAN)
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.exists(self.file("findings-review-round3.md")))
        write(self.handoff, "findings-review-round3.md", self.CLEAN)  # written by hand, not saved by the command
        code, out = self.script(*end, self.file("findings-review-round3.md"))
        self.assertEqual(code, 2, out)
        self.assertIn("not the file begin named", out)
        code, out = self.script(*end, self.file("findings-review.md"))
        self.assertEqual(code, 1, out)
        self.assertIn("end takes ", out)
        self.assertIn("findings-review-round2.md, the round saved whole after it", out)
        code, out = self.script(*end, self.file("findings-review-round2.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("findings: 1 blocking, 1 non-blocking", out)

    def test_only_the_next_round_is_taken(self):
        self.cut_findings()
        for number in ("99", "3", "02"):
            name = f"findings-review-round{number}.md"
            code, out = self.script("save-findings", self.file(name), stdin=self.REPLY)
            self.assertEqual(code, 1, out)
            self.assertFalse(os.path.exists(self.file(name)))
            write(self.handoff, name, self.REPLY)
            code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                    "--findings-file", self.file(name))
            self.assertEqual(code, 2, out)
        self.assertEqual(self.events()[-1]["kind"], "start")

    def test_each_cut_round_leads_to_the_next_one(self):
        self.cut_findings()
        write(self.handoff, "findings-review-round2.md", "blocking: src/a.py:3 cut")
        code, out = self.script("save-findings", self.file("findings-review.md"), stdin=self.REPLY)
        self.assertEqual(code, 1)
        self.assertIn("findings-review-round3.md", out)
        self.assertEqual(self.script("save-findings", self.file("findings-review-round3.md"), stdin=self.REPLY)[0], 0)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.file("findings-review-round3.md"))
        self.assertEqual(code, 0, out)


class ToolLine(unittest.TestCase):
    """The summary names the tool that ran: plugin.json version and the plugin folder's commit, else 'unmeasured'."""

    setUp = CollectRunSummary.setUp
    record = CollectRunSummary.record
    summary = CollectRunSummary.summary

    def plugin(self, manifest=True, in_git=False):
        """Return a plugin folder, with a plugin.json when asked and as a one-commit git repository when asked."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.join(folder.name, "plugin")
        if manifest:
            write(os.path.join(root, ".claude-plugin"), "plugin.json", '{"name": "x", "version": "7.8.9"}\n')
        else:
            os.makedirs(root)
        write(root, "file.txt", "x\n")
        if in_git:
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
            ident = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
            for args in (["init", "-q"], ["add", "."], [*ident, "commit", "-q", "-m", "one"]):
                subprocess.run(["git", "-C", root, *args], check=True, env=env, capture_output=True)
            self.head = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"], check=True, env=env,
                                       capture_output=True, text=True).stdout.strip()
        return root

    def tool(self, root, env=None):
        """Record one event, write the summary for that plugin folder and return its Tool line."""
        self.record("stage", "--stage", "build")
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir, "--plugin-dir", root, env=env)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            text = handle.read()
        lines = [line for line in text.splitlines() if line.startswith("- Tool:")]
        self.assertEqual(len(lines), 1, text)
        return lines[0]

    def test_a_git_plugin_folder_gives_its_version_and_commit(self):
        root = self.plugin(in_git=True)
        self.assertEqual(self.tool(root), f"- Tool: engineering-loop version 7.8.9 · commit {self.head}")

    def test_a_plugin_folder_outside_git_gives_the_version_and_unmeasured_commit(self):
        self.assertEqual(self.tool(self.plugin()), "- Tool: engineering-loop version 7.8.9 · commit unmeasured")

    def test_a_missing_plugin_json_gives_unmeasured_twice_because_no_tracked_manifest_ties_the_commit_to_it(self):
        root = self.plugin(manifest=False, in_git=True)
        self.assertEqual(self.tool(root), "- Tool: engineering-loop version unmeasured · commit unmeasured")

    def test_nothing_readable_gives_unmeasured_twice_never_blank(self):
        root = self.plugin(manifest=False)
        self.assertEqual(self.tool(root), "- Tool: engineering-loop version unmeasured · commit unmeasured")

    def test_an_unreadable_plugin_json_gives_unmeasured_version(self):
        root = self.plugin()
        write(os.path.join(root, ".claude-plugin"), "plugin.json", "{not json")
        self.assertEqual(self.tool(root), "- Tool: engineering-loop version unmeasured · commit unmeasured")

    def test_the_default_is_the_plugin_that_runs_the_script(self):
        self.record("stage", "--stage", "build")
        line = next(line for line in self.summary().splitlines() if line.startswith("- Tool:"))
        self.assertRegex(line, r"^- Tool: engineering-loop version \d+\.\d+\.\d+\S* · commit ([0-9a-f]{40}( \(modified\))?|unmeasured)$")

    UNMEASURED = "- Tool: engineering-loop version 7.8.9 · commit unmeasured"

    def git(self, root, *args):
        """Run git in a folder with no user config and return its text."""
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            env.pop(name, None)
        ident = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        return subprocess.run(["git", "-C", root, *ident, *args], check=True, env=env, capture_output=True,
                              text=True).stdout.strip()

    def test_a_plugin_copied_into_a_subfolder_of_another_repository_gives_unmeasured_commit(self):
        inner = self.plugin()
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        self.git(outer.name, "init", "-q")
        write(outer.name, "a.txt", "a\n")
        self.git(outer.name, "add", ".")
        self.git(outer.name, "commit", "-q", "-m", "outer")
        copy = os.path.join(outer.name, "sub", "plugin")
        shutil.copytree(inner, copy)
        self.assertEqual(self.tool(copy), self.UNMEASURED)

    def test_a_gitfile_pointing_at_another_repository_gives_unmeasured_commit(self):
        other = self.plugin(manifest=False, in_git=True)
        root = self.plugin()
        write(root, ".git", f"gitdir: {os.path.join(other, '.git')}\n")
        self.assertEqual(self.tool(root), self.UNMEASURED)

    def test_a_git_dir_in_the_environment_naming_another_repository_gives_unmeasured_commit(self):
        other = self.plugin(in_git=True)
        env = {"GIT_DIR": os.path.join(other, ".git"), "GIT_WORK_TREE": other}
        self.assertEqual(self.tool(self.plugin(), env=env), self.UNMEASURED)

    def test_a_git_dir_in_the_environment_does_not_hide_the_plugins_own_commit(self):
        other = self.plugin(in_git=True)
        root = self.plugin(in_git=True)
        env = {"GIT_DIR": os.path.join(other, ".git")}
        self.assertEqual(self.tool(root, env=env), f"- Tool: engineering-loop version 7.8.9 · commit {self.head}")

    def test_a_plugin_folder_with_uncommitted_changes_says_modified(self):
        root = self.plugin(in_git=True)
        head = self.head
        write(root, "new.txt", "untracked\n")
        self.assertEqual(self.tool(root), f"- Tool: engineering-loop version 7.8.9 · commit {head} (modified)")

    def test_a_deeply_nested_plugin_json_gives_unmeasured_version_and_write_still_exits_0(self):
        root = self.plugin()
        write(os.path.join(root, ".claude-plugin"), "plugin.json", "[" * 100000)
        self.assertEqual(self.tool(root), "- Tool: engineering-loop version unmeasured · commit unmeasured")

    def test_a_plugin_json_over_2_mb_gives_unmeasured_version_and_prints_nothing_to_stderr(self):
        root = self.plugin()
        pad = "x" * 2200000
        write(os.path.join(root, ".claude-plugin"), "plugin.json", '{"version": "7.8.9", "pad": "' + pad + '"}')
        self.record("stage", "--stage", "build")
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir, "--plugin-dir", root)
        self.assertEqual((code, err), (0, ""), out)
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            self.assertIn("- Tool: engineering-loop version unmeasured · commit unmeasured", handle.read())

    def test_this_repositorys_own_layout_reports_the_commit(self):
        folder = os.path.dirname(SCRIPTS)
        head = self.git(folder, "rev-parse", "HEAD")
        line = self.tool(folder)
        self.assertRegex(line, rf"^- Tool: engineering-loop version \S+ · commit {head}( \(modified\))?$")
