"""BUDGET-FIX: the run budget counts what ran, a saved reply keeps its tokens, a return is recorded once from its
file, the agent pre-hook fails inside its own timeout, and the summary's Gate refusals line counts this run only.
Each test of a fault is the reproduction of review C-R; each "still goes through" test is a correct run under a limit."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, run_script, write
from test_check_coverage import SPEC

sys.path.insert(0, SCRIPTS)

PLUGIN = os.path.dirname(SCRIPTS)
HOOKS_JSON = os.path.join(PLUGIN, "hooks", "claude-hooks.json")
CLEAN = "none: spec.md answers the idea, proven by its own lines\nfindings: 0 blocking, 0 non-blocking\n"


def settings(runs="none", tokens="none"):
    """Return the settings file's budget line."""
    return f"- Budget per run: [{runs}] agent runs · [{tokens}] tokens\n"


class Case(unittest.TestCase):
    """A spec folder with a spec and a settings file, driven by the commands and by the hook."""

    limits = settings()

    def setUp(self):
        """Make the spec folder, a loop home and an empty production repo."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.spec = os.path.join(self.root, "001-export")
        self.home = os.path.join(self.root, "home")
        self.repo = os.path.join(self.root, "prod")
        for path in (self.home, self.repo):
            os.makedirs(path)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        write(self.spec, "spec.md", SPEC)
        write(self.root, "engineering-loop.md", self.limits)
        self.env = {**os.environ, "ENGINEERING_LOOP_HOME": self.home}

    def run_summary(self, *args, stdin=None):
        """Run collect_run_summary.py; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", *args, cwd=self.repo, env=self.env, stdin=stdin)
        return code, out + err

    def begin(self, agent, task=None, stage="build", *more):
        """Run begin for an agent."""
        task_words = ["--task", task] if task else []
        return self.run_summary("begin", self.spec, "--stage", stage, "--agent", agent, *task_words,
                                "--model", "model-a", *more)

    def end(self, agent, task=None, stage="build", *more):
        """Run end for an agent."""
        task_words = ["--task", task] if task else []
        return self.run_summary("end", self.spec, "--stage", stage, "--agent", agent, *task_words, *more)

    def log(self):
        """Return the run log's events, or [] when there is none."""
        path = os.path.join(self.spec, ".run", "run-log.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def findings_path(self, name):
        """Return the path of a findings file under the spec folder's handoff folder."""
        return os.path.join(self.spec, ".run", "handoff", name)


class SavedReplyKeepsItsTokens(Case):
    """R1: a shell-less agent's reply is saved after the hook saw its tokens; the save must not lose them."""

    limits = settings(tokens="1,000,000")

    def hook_call(self, event, reply=None):
        """Return the hook input for the spec critic, which names its findings file."""
        spec = self.spec.replace(os.sep, "/")
        line = f"RUN-LOG: spec={spec} stage=spec agent=spec-critic-agent findings={spec}/.run/handoff/findings-spec.md"
        call = {"hook_event_name": event, "tool_name": "Agent",
                "tool_input": {"description": "critic", "prompt": f"Do it.\n{line}\n", "model": "model-a"}}
        if reply is not None:
            call["tool_response"] = reply
        return json.dumps(call)

    def critic_returns_then_reply_is_saved(self, tokens):
        """Run the hook's start and return of the critic (reply not saved yet), then save its reply."""
        target = self.findings_path("findings-spec.md")
        self.assertEqual(run_script("run_log_hook.py", "pre", stdin=self.hook_call("PreToolUse"))[0], 0)
        done = {"totalDurationMs": 60_000, "totalTokens": tokens}
        out = run_script("run_log_hook.py", "post", stdin=self.hook_call("PostToolUse", done))
        self.assertIn("reply not saved yet", out[1])
        code, out = self.run_summary("save-findings", self.spec, target, stdin=CLEAN)
        self.assertEqual(code, 0, out)

    def test_the_next_begin_is_not_refused_for_a_return_the_hook_measured(self):
        self.critic_returns_then_reply_is_saved(500)
        code, out = self.begin("planner-agent", "T01", "plan")
        self.assertEqual(code, 0, out)
        self.assertNotIn("cannot be checked", out)

    def test_the_closing_record_carries_the_tokens_the_hook_saw(self):
        self.critic_returns_then_reply_is_saved(500)
        closed = [event for event in self.log() if event["kind"] == "agent"]
        self.assertEqual([event.get("tokens") for event in closed], [500])
        code, out = self.run_summary("budget", self.spec)
        self.assertEqual(code, 0, out)
        self.assertIn("500 of 1,000,000 tokens", out)

    def test_a_run_over_the_token_limit_is_still_refused(self):
        self.critic_returns_then_reply_is_saved(1_000_000)
        code, out = self.begin("planner-agent", "T01", "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("1,000,000 tokens, limit 1,000,000", out)

    def test_a_return_with_no_token_count_is_still_unmeasured_not_zero(self):
        target = self.findings_path("findings-spec.md")
        self.begin("spec-critic-agent", None, "spec", "--findings-file", target)
        self.assertEqual(self.run_summary("save-findings", self.spec, target, stdin=CLEAN)[0], 0)
        code, out = self.begin("planner-agent", "T01", "plan")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING: 1 agent run(s) reported no token count", out)

    def test_tokens_seen_for_another_findings_file_are_not_taken(self):
        target = self.findings_path("findings-spec.md")
        self.begin("spec-critic-agent", None, "spec", "--findings-file", target)
        add = {"kind": "usage", "time": "2026-01-01T00:00:00Z", "stage": "spec", "agent": "spec-critic-agent",
               "tokens": 77, "findings_file": ".run/handoff/findings-other.md"}
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(add) + "\n")
        self.run_summary("save-findings", self.spec, target, stdin=CLEAN)
        closed = [event for event in self.log() if event["kind"] == "agent"]
        self.assertNotIn("tokens", closed[0])


class RunCount(Case):
    """R2: a return with no start is a run that ran; it must not cancel out an agent still running."""

    limits = settings(runs="2")

    def test_a_return_with_no_start_and_two_starts_are_three_runs_not_two(self):
        self.assertEqual(self.end("planner-agent", "T01", "plan", "--tokens", "5")[0], 0)  # the by-hand end: no start
        self.assertEqual(self.begin("builder-agent", "T01")[0], 0)
        code, out = self.begin("builder-agent", "T02")
        self.assertEqual(code, 1, out)
        self.assertIn("2 agent runs, limit 2", out)

    def test_the_budget_line_shows_every_run_that_ran(self):
        self.end("planner-agent", "T01", "plan", "--tokens", "5")
        self.begin("builder-agent", "T01")
        self.assertIn("2 of 2 agent runs", self.run_summary("budget", self.spec)[1])

    def test_a_run_that_started_and_returned_counts_once_and_the_limit_is_reached_exactly(self):
        for task in ("T01", "T02"):
            self.assertEqual(self.begin("builder-agent", task)[0], 0)
            self.assertEqual(self.end("builder-agent", task)[0], 0)
        code, out = self.begin("builder-agent", "T03")
        self.assertEqual(code, 1, out)
        self.assertIn("2 agent runs, limit 2", out)

    def test_a_cancelled_start_gives_its_slot_back(self):
        self.begin("builder-agent", "T01")
        self.run_summary("record", self.spec, "cancelled", "--stage", "build", "--agent", "builder-agent")
        self.assertEqual(self.begin("builder-agent", "T02")[0], 0)
        self.assertEqual(self.begin("builder-agent", "T03")[0], 0)
        self.assertEqual(self.begin("builder-agent", "T04")[0], 1)


class ReturnComesFromTheFile(Case):
    """R3: when the start named a findings file, the return's counts are the file's, and a return closes one start."""

    def named_start(self):
        """Begin the reviewer with a findings file; return the file's path."""
        target = self.findings_path("T01/findings-review.md")
        self.assertEqual(self.begin("reviewer-agent", "T01", "build", "--findings-file", target)[0], 0)
        return target

    def test_a_second_return_for_the_same_start_is_refused_by_record_agent(self):
        self.begin("builder-agent", "T01")
        self.end("builder-agent", "T01")
        args = ("record", self.spec, "agent", "--stage", "build", "--agent", "builder-agent", "--task", "T01")
        code, out = self.run_summary(*args)
        self.assertNotEqual(code, 0, out)
        self.assertIn("already recorded", out)
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent"])

    def test_record_agent_cannot_close_a_start_that_named_a_findings_file_with_counts_from_flags(self):
        self.named_start()
        code, out = self.run_summary("record", self.spec, "agent", "--stage", "build", "--agent", "reviewer-agent",
                                     "--task", "T01", "--blocking", "0", "--non-blocking", "0")
        self.assertNotEqual(code, 0, out)
        self.assertIn("findings file", out)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_end_with_flag_counts_and_no_file_does_not_close_a_start_that_named_a_file(self):
        self.named_start()
        code, out = self.end("reviewer-agent", "T01", "build", "--blocking", "0", "--non-blocking", "0")
        self.assertNotEqual(code, 0, out)
        self.assertIn("findings file", out)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_end_with_its_file_still_records_the_count_the_file_holds(self):
        target = self.named_start()
        write(self.spec, ".run/handoff/T01/findings-review.md",
              "blocking: R1 has no test\nfindings: 1 blocking, 0 non-blocking\n")
        code, out = self.end("reviewer-agent", "T01", "build", "--findings-file", target)
        self.assertEqual(code, 0, out)
        closed = [event for event in self.log() if event["kind"] == "agent"]
        self.assertEqual([(event["blocking"], event["non_blocking"]) for event in closed], [(1, 0)])

    def test_a_by_hand_return_for_a_start_that_named_no_file_still_takes_its_counts_from_flags(self):
        self.begin("builder-agent", "T01")
        code, out = self.end("builder-agent", "T01", "build", "--blocking", "0", "--non-blocking", "2")
        self.assertEqual(code, 0, out)
        self.assertEqual([event.get("non_blocking") for event in self.log() if event["kind"] == "agent"], [2])


class HookLockWait(Case):
    """R6: the agent pre-hook waits on the budget lock for less than its own timeout, then refuses in a way the run sees."""

    def hook_timeout(self):
        """Return the timeout the hook config gives the Agent pre-hook."""
        with open(HOOKS_JSON, encoding="utf-8") as handle:
            hooks = json.load(handle)["hooks"]["PreToolUse"]
        return next(group["hooks"][0]["timeout"] for group in hooks if group["matcher"] == "Agent")

    def pre_call(self):
        """Return the hook input for a planner start."""
        spec = self.spec.replace(os.sep, "/")
        tool = {"description": "plan", "model": "model-a", "prompt": f"Do it.\nRUN-LOG: spec={spec} stage=plan agent=planner-agent task=T01\n"}
        return json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": tool})

    def test_the_wait_is_shorter_than_the_hooks_own_timeout(self):
        import collect_run_summary_budget as budget
        self.assertLess(budget.HOOK_LOCK_WAIT, self.hook_timeout())

    def test_a_held_budget_lock_ends_the_hook_inside_its_timeout_with_a_refusal_the_run_sees(self):
        write(self.spec, ".run/budget.lock", "")
        started = time.monotonic()
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "run_log_hook.py"), "pre"], input=self.pre_call(),
                              capture_output=True, text=True, timeout=self.hook_timeout(), check=False)
        self.assertLess(time.monotonic() - started, self.hook_timeout())
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("budget lock", done.stderr)
        self.assertEqual(self.log(), [])  # no start was recorded, and the call is refused, not let through

    def test_with_no_lock_held_the_start_is_recorded_at_once(self):
        started = time.monotonic()
        code, out, err = run_script("run_log_hook.py", "pre", stdin=self.pre_call())
        self.assertEqual(code, 0, out + err)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_the_commands_keep_their_longer_wait_for_a_by_hand_begin(self):
        import collect_run_summary_budget as budget
        self.assertGreaterEqual(budget.LOCK_WAIT, 30)


class GateRefusalsOfThisRun(Case):
    """R4: the Gate refusals line counts the sessions of this run, not every session the gate kept for the repo."""

    def gate_record(self, **sessions):
        """Write the gate's record: {session: (last call stamp, refusals by rule id)} for the repo."""
        held = {name: {"calls": 3, "seen": seen, "denies": denies} for name, (seen, denies) in sessions.items()}
        with open(os.path.join(self.home, "hook-seen.json"), "w", encoding="utf-8") as handle:
            json.dump({"repos": {os.path.realpath(self.repo): {"calls": 9, "sessions": held}}}, handle)

    def written(self):
        """Write the run summary and return its Gate refusals line."""
        self.run_summary("record", self.spec, "stage", "--stage", "ship")
        started = self.log()[0]["time"]
        return started, self.gate_line_after(started)

    def gate_line_after(self, _started):
        """Write the summary; return its Gate refusals line."""
        code, out = self.run_summary("write", self.spec)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            return next(line for line in handle.read().splitlines() if line.startswith("- Gate refusals:"))

    def test_a_session_that_ended_before_the_run_started_is_not_counted(self):
        self.gate_record(old=("2020-01-01T00:00:00Z", {"timeout": 9}), mine=("2999-01-01T00:00:00Z", {"timeout": 2}))
        _started, line = self.written()
        self.assertEqual(line, "- Gate refusals: at most 2 (timeout ×2) · from the gate's own record"
                         "; a session already running when the run began is counted whole")

    def test_only_older_sessions_means_none_for_this_run_not_their_total(self):
        self.gate_record(old=("2020-01-01T00:00:00Z", {"timeout": 9}))
        _started, line = self.written()
        self.assertTrue(line.startswith("- Gate refusals: 0"), line)
        self.assertNotIn("9", line)

    def test_a_session_with_no_time_cannot_be_tied_to_this_run_and_is_not_counted(self):
        held = {"x": {"calls": 3, "denies": {"timeout": 4}}}
        with open(os.path.join(self.home, "hook-seen.json"), "w", encoding="utf-8") as handle:
            json.dump({"repos": {os.path.realpath(self.repo): {"calls": 9, "sessions": held}}}, handle)
        _started, line = self.written()
        self.assertNotIn("4", line)


if __name__ == "__main__":
    unittest.main()
