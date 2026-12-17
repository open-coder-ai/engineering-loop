"""Tests for project_step.py retry, a stale record an earlier attempt left, and the status rebuilt from the records."""
import json
import os
import sys
import time
import unittest

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2
from test_project_step import StepHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_run_usage  # noqa: E402
import project_status_rebuild  # noqa: E402

VERIFIED = ("# Verify alpha\n- Commit verified: " + "a" * 40 + " · Spec: sha256 x\n"
            "- Requirements: 22 · Pass: 22 · Fail: 0 · Cannot tell: 0\n")


class Retry(StepLayout2):
    """retry puts a failed feature back to ready by the driver's own save, and refuses what is not safe."""

    def fail_alpha(self, start=True):
        """Run alpha with an agent that crashes, until the driver fails it."""
        if start:
            self.started()
        self.plan(alpha="crash")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "failed")

    def test_a_failed_feature_is_retried_without_editing_status_json_and_is_then_delivered(self):
        """After a failure: retry says what failed, the feature is ready again, and its next run merges."""
        self.fail_alpha()
        out = self.ok("retry", "--feature", "alpha", split=False)
        entry = self.status()["items"]["alpha"]
        self.assertEqual((entry["state"], entry["attempts"], entry["retries"]), ("ready", 0, 1), entry)
        self.assertIn("ended twice without a result", entry["last_failure"])
        self.assertIn("retry 1 of 2", out)
        self.plan(alpha="merge")
        self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_a_retry_is_refused_while_the_claim_is_live(self):
        """A run on record whose process lives holds the feature: retry refuses and changes nothing."""
        self.started()
        self.plan(alpha="hang")
        process = self.start_process("run", "--feature", "alpha", split=False)
        try:
            end = time.monotonic() + 60
            while time.monotonic() < end and not os.path.exists(os.path.join(self.tmp, "started-alpha")):
                time.sleep(0.1)
            before = self.status()["items"]["alpha"]
            got, out, err = self.step("retry", "--feature", "alpha", split=False)
            self.assertEqual(got, 2, out + err)
            self.assertIn("live run or session", err)
            self.assertEqual(self.status()["items"]["alpha"]["state"], before["state"])
            self.assertNotIn("retries", self.status()["items"]["alpha"])
        finally:
            process.kill()
            process.communicate()

    def test_only_a_failed_feature_is_retried_and_a_third_retry_is_refused(self):
        """A ready feature is not failed; after two retries the third refuses and names a person."""
        self.started()
        got, out, err = self.step("retry", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("not failed", err)
        self.fail_alpha(start=False)
        for number in (1, 2):
            self.ok("retry", "--feature", "alpha", split=False)
            self.ok("run", "--feature", "alpha", split=False, code=1)
            self.assertEqual(self.status()["items"]["alpha"]["retries"], number)
        got, out, err = self.step("retry", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("retried 2 times already", err)

    def test_retry_names_the_checkout_an_earlier_attempt_left(self):
        """The old work checkout is not touched by retry; it is named, and the next run settles it."""
        self.fail_alpha()
        left = os.path.join(self.home, "work", "demo", "alpha")
        write(left, "note.txt", "unsaved\n")
        out = self.ok("retry", "--feature", "alpha", split=False)
        self.assertIn(left, out)
        self.assertTrue(os.path.exists(os.path.join(left, "note.txt")))
        self.plan(alpha="merge")
        out = self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged", out)
        self.assertIn("kept", out)  # settled at the run: moved aside, never deleted
        self.assertTrue(os.path.exists(os.path.join(left + ".left-1", "note.txt")))


class RetryAParked(StepLayout2):
    """A parked feature is never run again by the driver; the park names retry, and retry makes it ready."""

    def test_the_park_names_retry_and_a_retry_runs_the_feature_again(self):
        """The stop after a park says how to run it again; resume, retry and run end it merged."""
        self.started()
        self.plan(alpha="forge_moved")
        out = self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertIn("project_step.py retry --feature alpha", out)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "parked")
        got, out, err = self.step("retry", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)  # the project is stopped at the park: resume first
        self.assertIn("stopped", err)
        self.plan(alpha="merge")
        self.ok("resume")
        self.ok("retry", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "ready")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")


class StaleSpecFolder(StepLayout2):
    """A result.json an earlier attempt left in the feature's folder: cleared when committed, else named."""

    def leave(self, commit):
        """Put an earlier attempt's result.json in alpha's folder, committed in the specs repo or not."""
        path = os.path.normpath(write(os.path.join(self.project, self.SPLIT), "alpha/result.json",
                                      json.dumps({"feature": "alpha", "state": "failed", "commit": None,
                                                  "reason": "old"})))
        if commit:
            self.git("add", "-A", repo=self.specs)
            self.git("commit", "-q", "-m", "an earlier attempt", repo=self.specs)
        return path

    def test_a_committed_leftover_is_cleared_and_the_run_goes_on(self):
        """Nothing to lose (the specs repo holds it): the file is removed, the removal committed, the feature merges."""
        self.started()
        path = self.leave(commit=True)
        out = self.ok("run", "--feature", "alpha", split=False)
        self.assertIn("cleared the result.json an earlier attempt left", out)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged", out)
        shown = self.git("log", "--format=%s", "--", path, repo=self.specs)
        self.assertIn("earlier attempt's result.json cleared", shown)

    def test_an_uncommitted_leftover_is_named_and_nothing_runs(self):
        """It could hold work the specs repo lacks: the refusal names the file, no session starts, the file stays."""
        self.started()
        path = self.leave(commit=False)
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn(path, err)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(self.events_text(), "")
        self.assertNotEqual(self.status()["items"]["alpha"]["state"], "running")


class RestartFloor(StepHarness):
    """Layout 1 after a restart with no status: a folder an earlier attempt left for the item is resumed or named."""

    def leave(self, name, item, progress=True):
        """Commit a numbered spec folder whose item.json names the item, with a plan.md as the earlier attempt's work."""
        folder = os.path.join(self.folder, name)
        write(folder, "item.json", json.dumps({"item": item, "base": "x", "approval": "0" * 64}))
        if progress:
            write(folder, "plan.md", "# Plan\n")
        self.run_git(self.specs, "add", "-A")
        self.run_git(self.specs, "commit", "-q", "-m", "an earlier attempt")
        return folder

    def test_an_earlier_folder_with_progress_is_resumed_not_rejected_by_the_floor(self):
        """The old 001 folder is below the fresh floor: the item took two sessions and ended without a result."""
        self.leave("001-w001", "W001")
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        status = self.status()
        self.assertEqual((status["items"]["W001"]["state"], status["items"]["W001"]["spec"]), ("merged", "001-w001"))
        self.assertEqual(status["items"]["W001"]["attempts"], 1)
        self.assertEqual(self.events_seen().count("session W001"), 1)

    def test_two_folders_naming_the_item_with_progress_are_named_in_the_refusal(self):
        """Not guessed between: the refusal lists both and says how to clean up; no session starts."""
        self.leave("001-w001", "W001")
        self.leave("002-w001-again", "W001", progress=False)
        self.ok("start")
        self.ok("tip")
        out = self.ok("run", "--item", "W001", code=2)
        self.assertIn("001-w001", out)
        self.assertIn("002-w001-again", out)
        self.assertIn("git rm -r", out)
        self.assertNotIn("session W001", self.events_seen())


class Tokens(unittest.TestCase):
    """A session's tokens are every API message, not the last call's."""

    @staticmethod
    def message(number, usage):
        """Return one transcript row of an API message."""
        return {"type": "assistant", "message": {"id": f"msg_{number}", "usage": usage}}

    def test_every_message_is_summed_once_and_the_last_call_alone_is_not_the_total(self):
        """Three messages (one in two rows) and a last call of 100: the total is all of them, once."""
        rows = [self.message(1, {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 1000}),
                self.message(1, {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 1000}),
                self.message(2, {"input_tokens": 20, "output_tokens": 5, "cache_creation_input_tokens": 300,
                                 "cache_read_input_tokens": 2000}),
                self.message(3, {"input_tokens": 1, "output_tokens": 99}),
                {"type": "result", "usage": {"input_tokens": 1, "output_tokens": 99}}]
        self.assertEqual(project_run_usage.usage_of(json.dumps(rows)), (3440, 3000))

    def test_the_results_model_usage_gives_the_session_total_with_its_subagents(self):
        """modelUsage sums every model; a bigger total than the last call's wins."""
        result = {"type": "result", "usage": {"input_tokens": 3, "output_tokens": 4},
                  "modelUsage": {"one": {"inputTokens": 100, "outputTokens": 50, "cacheReadInputTokens": 9000,
                                         "cacheCreationInputTokens": 200},
                                 "two": {"inputTokens": 1, "outputTokens": 2, "cacheReadInputTokens": 3}}}
        self.assertEqual(project_run_usage.usage_of(json.dumps(result)), (9356, 9003))

    def test_a_result_with_only_its_own_usage_reads_as_before(self):
        """No modelUsage and no messages: the old reading, and nothing at all stays unmeasured."""
        self.assertEqual(project_run_usage.usage_of('{"usage": {"input_tokens": 3, "output_tokens": 4}}'), (7, 0))
        self.assertIsNone(project_run_usage.usage_of('{"usage": {}}'))
        self.assertIsNone(project_run_usage.usage_of("done"))


class StatusFromRecords(StepLayout2):
    """status.json and status.md are rebuilt from the folders on every write."""

    def test_a_feature_with_a_spec_folder_and_a_verify_record_is_never_shown_as_blocked_with_no_spec(self):
        """Records of a feature run outside the driver: its row names the folder and the verified count."""
        self.started()
        folder = os.path.join(self.project, self.SPLIT, "beta")
        write(folder, "verify.md", VERIFIED)
        events = [{"kind": "agent", "time": "2026-12-14T15:00:00Z", "stage": "spec", "agent": "a", "tokens": 1000},
                  {"kind": "agent", "time": "2026-12-14T16:50:00Z", "stage": "build", "agent": "b", "tokens": 2500},
                  {"kind": "stage", "time": "2026-12-14T17:00:00Z", "stage": "ship"}]
        write(folder, ".run/run-log.jsonl", "".join(json.dumps(one) + "\n" for one in events))
        self.ok("tip")
        entry = self.status()["items"]["beta"]
        self.assertEqual((entry["spec"], entry["verified"], entry["agent_runs"]), ("beta", "22/22", 2), entry)
        self.assertEqual((entry["logged_seconds"], entry["logged_tokens"]), (7200, 3500))
        self.assertEqual(self.status()["totals"]["logged_tokens"], 3500)
        with open(os.path.join(self.project, self.SPLIT, "status.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertRegex(text, r"\| beta \| \w+ \(verified 22/22\) \| beta \|")
        self.assertIn("- beta: 2h00m in the run log, 3500 tokens the agents reported", text)

    def test_a_blocked_feature_with_records_shows_what_the_records_say(self):
        """Blocked by the backlog's rules, yet verified on disk: the state cell says both, the spec cell is filled."""
        entry = {**project_run.new_item(), "state": "blocked", "spec": "beta", "verified": "22/22"}
        self.assertEqual(project_status_rebuild.state_cell(entry), "blocked (verified 22/22)")
        merged = {**entry, "state": "merged"}
        self.assertEqual(project_status_rebuild.state_cell(merged), "merged")
        self.assertEqual(project_status_rebuild.seconds_text(6600), "1h50m")
        self.assertEqual(project_status_rebuild.seconds_text(750), "12m30s")

    def test_an_item_with_no_run_record_is_left_as_it_is(self):
        """A feature that never ran keeps no spec and no counts: the folder alone is no record."""
        self.started()
        entry = self.status()["items"]["gamma"]
        self.assertIsNone(entry["spec"])
        self.assertEqual(entry["agent_runs"], 0)
        self.assertNotIn("verified", entry)
        with open(os.path.join(self.project, self.SPLIT, "status.md"), encoding="utf-8") as handle:
            self.assertNotIn("From the records", handle.read())


if __name__ == "__main__":
    unittest.main()
