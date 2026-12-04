"""Tests for project_step.py: the driver's checks run around each item's sub-agent, against the driver's stand-ins."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_step  # noqa: E402

BACKLOG = """# Backlog: demo

## M1: first

### W001: Skeleton
- After: none
- Kind: skeleton

### W002: Needs W001
- After: W001

### W003: Stands alone
- After: none
"""
TEST = "tests/test_w1.py"


class StepHarness(ProjectHarness):
    """The driver's sandbox (repos, stand-in checks, stand-in agent), with a three-item backlog."""

    def setUp(self):
        """Build the sandbox and give it three items."""
        super().setUp()
        write(self.project, "backlog.md", BACKLOG)
        self.env["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp, "claude")

    def step(self, name, *extra):
        """Run one step and return (exit code, output, error text)."""
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_step.py"), name, "--repo", self.prod,
                               *self.checks(), *extra], capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env}, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def begun(self, item):
        """Begin an item, require it to be begun, and return what begin printed as {name: value}."""
        code, out, err = self.step("begin", "--item", item)
        self.assertEqual(code, 0, out + err)
        return dict(line.split(": ", 1) for line in out.splitlines() if ": " in line)

    def sub_agent(self, shown):
        """Run the driver tests' stand-in agent on the prompt begin printed, as the item's sub-agent."""
        agent = os.path.join(self.tmp, "agent.py")
        subprocess.run([sys.executable, agent, shown["prompt"], "dontAsk"], check=False, capture_output=True,
                       env={**os.environ, **self.env}, timeout=300)  # a sub-agent may crash: deliver judges it

    def item(self, item, *extra):
        """Begin an item, run its sub-agent, deliver it; return deliver's (exit code, output, error text)."""
        self.sub_agent(self.begun(item))
        return self.step("deliver", "--item", item, *extra)

    def head(self):
        """Return where the project branch is on the bare origin."""
        return self.run_git(self.origin, "rev-parse", "project/demo")


class SameAsTheDriver(StepHarness):
    """A three-item project delivered through begin and deliver ends where the driver's run of it ends."""

    def summary(self, status):
        """Return what both paths must agree on: each item's state, attempts and runs, and the project's outcome."""
        items = {name: (one["state"], one["attempts"], one["agent_runs"], bool(one["commit"]))
                 for name, one in status["items"].items()}
        return items, status["totals"]["sessions"], status["incomplete"], status["stopped"]["reason"]

    def test_three_items_end_in_the_driver_states(self):
        self.set_plan({"W002": "fail"})
        self.assertEqual(self.step("start")[0], 0)
        self.assertEqual(self.item("W001")[0], 0)
        code, out, _ = self.item("W002")
        self.assertEqual(code, 1, out)
        self.assertIn("W002: failed (stand-in fail)", out)
        self.assertEqual(self.item("W003")[0], 0)
        code, _, err = self.step("begin", "--item", "W003")
        self.assertEqual(code, 2)
        self.assertIn("no item is left to begin", err)
        self.assertEqual(self.driver("finish")[0], 1)
        steps = self.status()
        driver = type(self)("setUp")
        driver.setUp()
        self.addCleanup(driver.doCleanups)
        driver.set_plan({"W002": "fail"})
        code, out, err = driver.driver("start")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.summary(steps), self.summary(driver.status()))
        self.assertEqual(self.states(), {"W001": "merged", "W002": "failed", "W003": "merged"})
        self.assertEqual(steps["totals"]["modes"], {"sub-agent": 3})
        self.assertIsNone(steps["totals"]["tokens"])  # no session id given: unmeasured, never guessed
        self.assertTrue(os.path.exists(os.path.join(self.folder, "project-verify.md")))
        for name in ("W001", "W003"):
            commit = steps["items"][name]["commit"]
            self.assertEqual(self.run_git(self.origin, "merge-base", "--is-ancestor", commit, "project/demo"), "")


class Refusals(StepHarness):
    """Each step refuses out of order, and the project branch never moves for a refused step."""

    def setUp(self):
        """Start the project."""
        super().setUp()
        self.assertEqual(self.step("start")[0], 0)
        self.start = self.head()

    def refused(self, name, item, words):
        """Require a step to exit 2 with the words, and to leave status.json and the project branch as they were."""
        before = self.status()
        code, out, err = self.step(name, "--item", item)
        self.assertEqual(code, 2, out + err)
        self.assertIn(words, err)
        self.assertEqual(self.status(), before)
        self.assertEqual(self.head(), self.start)

    def test_an_item_out_of_the_drivers_order_is_refused(self):
        self.refused("begin", "W002", "W002 is not the next item: the driver's order begins W001 now")

    def test_begin_twice_is_refused(self):
        self.begun("W001")
        self.refused("begin", "W001", "W001 is begun and not delivered")
        self.refused("begin", "W003", "W001 is begun and not delivered")

    def test_deliver_without_begin_is_refused(self):
        self.refused("deliver", "W001", "W001 has no begin record")

    def test_deliver_twice_is_refused(self):
        self.assertEqual(self.item("W001")[0], 0)
        self.start = self.head()
        self.refused("deliver", "W001", "W001 has no begin record")

    def test_begin_after_a_park_is_refused_for_the_parked_item(self):
        self.set_plan({"W001": "park"})
        code, out, _ = self.item("W001")
        self.assertEqual(code, 1, out)
        self.assertIn("W001 is parked: stand-in park", out)
        self.assertIn("W001 is parked", self.status()["stopped"]["reason"])
        self.refused("begin", "W001", "W001 is not the next item: the driver's order begins W003 now")
        self.refused("begin", "W002", "W002 is not the next item")

    def test_a_changed_approval_stops_the_delivery(self):
        self.sub_agent(self.begun("W001"))
        with open(os.path.join(self.project, "approval.json"), encoding="utf-8") as handle:
            approval = json.load(handle)
        write(self.project, "approval.json", json.dumps({**approval, "note": "changed"}))
        code, out, err = self.step("deliver", "--item", "W001")
        self.assertEqual(code, 1, out + err)
        self.assertIn("approval.json changed after the run began", out)
        self.assertEqual(self.status()["stopped"]["reason"], "approval.json changed after the run began")
        self.assertNotEqual(self.states()["W001"], "merged")
        self.assertEqual(self.head(), self.start)

    def test_a_second_attempt_without_a_result_fails_the_item(self):
        self.set_plan({"W001": "crash"})
        code, out, _ = self.item("W001")
        self.assertEqual((code, "W001: no result.json; begin it again (attempt 2 of 2)"), (1, out.strip()))
        code, out, _ = self.item("W001")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.status()["items"]["W001"]["reason"], "ended twice without a result")
        self.assertEqual(self.states(), {"W001": "failed", "W002": "blocked", "W003": "ready"})


class LockedTests(StepHarness):
    """A test the item changed after committing it, under a lock written later, parks the item: a person looks."""

    def git_prod(self, *args):
        """Run git in the production clone."""
        return self.run_git(self.prod, *args)

    def test_a_lock_rewritten_after_the_test_was_committed_parks(self):
        self.assertEqual(self.step("start")[0], 0)
        start = self.head()
        shown = self.begun("W001")
        spec, branch = shown["spec folder"], shown["branch"]
        self.git_prod("fetch", "-q", "origin")
        self.git_prod("checkout", "-q", "-B", branch, "origin/project/demo")
        write(self.prod, TEST, "assert 1 == 1\n")
        self.git_prod("add", "-A")
        self.git_prod("commit", "-q", "-m", "W001 tests")
        write(self.prod, TEST, "assert True  # loosened\n")
        self.git_prod("commit", "-q", "-am", "W001 loosens its test")
        code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--also", TEST,
                                    "--repo", self.prod, env=self.env)
        self.assertEqual(code, 0, out + err)
        tip = self.git_prod("rev-parse", "HEAD")
        self.git_prod("push", "-q", "origin", f"{branch}:refs/heads/{branch}")
        write(spec, "verify.md", f"Commit verified: {tip}\n")
        self.run_git(self.specs, "add", "--", spec)
        self.run_git(self.specs, "commit", "-q", "-m", "W001 lock and record")
        write(spec, "result.json", json.dumps({"item": "W001", "state": "merged", "commit": tip, "reason": None}))
        code, out, err = self.step("deliver", "--item", "W001")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.states()["W001"], "parked")
        reason = self.status()["items"]["W001"]["reason"]
        self.assertIn("a person must look", reason)
        self.assertIn("project_run.py unpark --item W001", reason)
        self.assertIn("W001 is parked", self.status()["stopped"]["reason"])
        self.assertEqual(self.head(), start)


class Usage(StepHarness):
    """A sub-agent's usage is read from its transcripts when deliver is given its id, and counted once."""

    def transcript(self, session):
        """Write a transcript of one assistant message for the session, where Claude Code keeps them."""
        row = {"sessionId": session, "type": "assistant",
               "message": {"id": "m1", "usage": {"input_tokens": 7, "output_tokens": 3}}}
        write(os.path.join(self.env["CLAUDE_CONFIG_DIR"], "projects", "sandbox"), f"{session}.jsonl",
              json.dumps(row) + "\n")

    def test_a_crash_after_counting_counts_nothing_twice(self):
        self.assertEqual(self.step("start")[0], 0)
        self.transcript("s-1")
        self.sub_agent(self.begun("W001"))
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(
                project_run, "reconcile_delivery", side_effect=KeyboardInterrupt), \
                contextlib.redirect_stdout(out), self.assertRaises(KeyboardInterrupt):
            project_step.main(["deliver", "--item", "W001", "--repo", self.prod, "--session", "s-1", *self.checks()])
        self.assertEqual(self.status()["totals"]["tokens"], 10)
        code, out, err = self.step("deliver", "--item", "W001", "--session", "s-1")
        self.assertEqual(code, 0, out + err)
        totals = self.status()["totals"]
        self.assertEqual((totals["tokens"], totals["sessions"], totals["sessions_measured"]), (10, 1, 1))
        self.assertEqual(self.status()["items"]["W001"]["session_ids"], ["s-1"])
        self.assertEqual(self.states()["W001"], "merged")


if __name__ == "__main__":
    unittest.main()
