"""Tests of tools/run_cost.py against recorded fixtures: each field, and a run with missing records."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import run_cost  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "run_cost")
DONE = os.path.join(FIXTURES, "done")
TRANSCRIPT = os.path.join(FIXTURES, "transcript.jsonl")
UNIT = "unittest discover"


def run(*argv):
    """Return the one change run_cost prints as JSON for the arguments."""
    out = io.StringIO()
    with redirect_stdout(out):
        code = run_cost.main(list(argv) + ["--json"])
    assert code == 0
    return json.loads(out.getvalue().splitlines()[0])


class FromLog(unittest.TestCase):
    """The fields the run log and the summary hold."""

    def test_log_fields(self):
        got = run(DONE)
        self.assertEqual(got["change"], "done")
        self.assertEqual(got["named_sessions"], 2)
        self.assertEqual(got["retries"], 1)
        self.assertEqual(got["tokens"], 1500)
        self.assertEqual(got["wall_clock_seconds"], 480.0)
        self.assertEqual(got["approvals"], 3)  # two questions and one refusal only a person could clear

    def test_completed_yes_when_a_pr_is_open_and_verify_passed(self):
        self.assertEqual(run(DONE)["completed"], "yes")

    def test_completed_yes_for_a_quick_runs_result_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = os.path.join(tmp, "s")
            shutil.copytree(DONE, spec)
            for result, wanted in (("PR open #4, merge policy: pr-only (only a person merges), verified abc123", "yes"),
                                   ("PR open #4 was not made", "no"), ("stopped: PR open #4, later", "no")):
                with open(os.path.join(spec, "run-summary.md"), "w", encoding="utf-8") as handle:
                    handle.write(f"- Result: {result} · Started a · Finished b\n")
                self.assertEqual(run(spec)["completed"], wanted, result)

    def test_completed_no_when_stopped_or_a_result_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = os.path.join(tmp, "s")
            shutil.copytree(DONE, spec)
            with open(os.path.join(spec, "run-summary.md"), "w", encoding="utf-8") as handle:
                handle.write("- Result: stopped: budget · Started a · Finished b\n")
            self.assertEqual(run(spec)["completed"], "no")
            shutil.copy(os.path.join(DONE, "run-summary.md"), spec)
            with open(os.path.join(spec, "verify.md"), "a", encoding="utf-8") as handle:
                handle.write("| R3 | z | t | yes | c | fail | no |\n")
            self.assertEqual(run(spec)["completed"], "no")

    def test_commits_checked_in_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, spec = os.path.join(tmp, "r"), os.path.join(tmp, "s")
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit",
                            "-q", "--allow-empty", "-m", "x"], check=True)
            sha = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                                 check=True).stdout.strip()
            os.makedirs(os.path.join(spec, ".run"))
            with open(os.path.join(spec, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"kind": "task", "commit": [sha, "0" * 40]}) + "\n")
            self.assertEqual(run(spec, "--repo", repo)["commits_in_git"], 1)
            self.assertEqual(run(spec)["commits_in_git"], "unmeasured")

    def test_cost_sums_session_results(self):
        got = run(DONE, "--session-result", os.path.join(FIXTURES, "result1.json"),
                  "--session-result", os.path.join(FIXTURES, "result2.json"))
        self.assertEqual(got["cost_usd"], 0.75)


class FromTranscript(unittest.TestCase):
    """The fields only a host transcript holds."""

    def test_transcript_fields(self):
        got = run(DONE, "--transcript", TRANSCRIPT, "--suite-command", UNIT)
        self.assertEqual(got["orchestrator_turns"], 3)
        self.assertEqual(got["unnamed_sessions"], 1)
        self.assertEqual(got["resumes"], 1)
        self.assertEqual(got["full_suite_runs"], 1)
        self.assertEqual((got["files_read_distinct"], got["files_read_repeat"]), (2, 1))
        self.assertEqual(got["human_prompts"], 2)

    def test_a_call_or_row_written_twice_counts_once(self):
        got = run(DONE, "--transcript", os.path.join(FIXTURES, "repeated.jsonl"), "--suite-command", UNIT)
        self.assertEqual(got["full_suite_runs"], 2)  # t2 once, and t4: the same text under another id is another call
        self.assertEqual(got["unnamed_sessions"], 1)
        self.assertEqual((got["files_read_distinct"], got["files_read_repeat"]), (2, 1))  # two calls with no id both count
        self.assertEqual(got["orchestrator_turns"], 3)
        self.assertEqual(got["human_prompts"], 1)

    def test_without_a_suite_command_the_suite_runs_are_unmeasured(self):
        self.assertEqual(run(DONE, "--transcript", TRANSCRIPT)["full_suite_runs"], "unmeasured")


class MissingRecords(unittest.TestCase):
    """A run with no records prints unmeasured, never a number."""

    def test_empty_spec_folder_is_all_unmeasured(self):
        with tempfile.TemporaryDirectory() as tmp:
            got = run(tmp)
        self.assertEqual({name: got[name] for name in run_cost.FIELDS}, {name: "unmeasured" for name in run_cost.FIELDS})

    def test_no_transcript_leaves_transcript_fields_unmeasured_and_false_refusals_always(self):
        got = run(DONE)
        for name in ("unnamed_sessions", "orchestrator_turns", "resumes", "files_read_distinct", "human_prompts",
                     "false_refusals", "cost_usd"):
            self.assertEqual(got[name], "unmeasured", name)

    def test_unreadable_transcript_is_unmeasured(self):
        self.assertEqual(run(DONE, "--transcript", os.path.join(FIXTURES, "nope.jsonl"))["human_prompts"],
                         "unmeasured")

    def test_one_event_gives_no_wall_clock_and_no_tokens_means_unmeasured_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".run"))
            with open(os.path.join(tmp, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"kind": "agent", "stage": "build", "agent": "a", "time": "2026-12-01T10:00:00Z"})
                             + "\n")
            got = run(tmp)
            self.assertEqual((got["wall_clock_seconds"], got["tokens"]), ("unmeasured", "unmeasured"))

    def test_text_output_and_a_missing_folder(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(run_cost.main([DONE]), 0)
        self.assertIn("  retries: 1\n", out.getvalue())
        self.assertEqual(run_cost.main([os.path.join(FIXTURES, "absent")]), 2)


if __name__ == "__main__":
    unittest.main()
