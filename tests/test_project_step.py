"""Tests for project_step.py: the driver's own steps, one per call, run beside each other against the stand-ins."""
import json
import os
import signal
import subprocess
import sys
import time
import unittest

from helpers import SCRIPTS, write
from test_project_run import ProjectHarness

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
# The stand-in checks reach a step only through this test wrapper: project_step.py itself offers no override.
WRAPPER = """import json, sys
sys.path.insert(0, {scripts!r})
import project_run, project_step
over = json.load(open({overrides!r}))
real = project_run.context
def context(args):
    for key, value in over.items():
        setattr(args, key, value)
    return real(args)
project_run.context = context
sys.exit(project_step.main())
"""


class StepHarness(ProjectHarness):
    """The driver's sandbox (repos, stand-in checks and agent), with a three-item backlog."""

    def setUp(self):
        """Build the sandbox, give it three items and write the test wrapper."""
        super().setUp()
        write(self.project, "backlog.md", BACKLOG)
        rc = f"{sys.executable} {self.rc_script} "
        overrides = write(self.tmp, "overrides.json", json.dumps({
            "backlog_check": rc + self.rc, "preflight": rc + self.rc, "gate_check": rc + self.gate_rc,
            "agent_command": self.agent_command}))
        self.wrapper = write(self.tmp, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))

    def argv(self, name, *extra):
        """Return the command line of one step, run through the test wrapper."""
        return [sys.executable, self.wrapper, name, "--repo", self.prod, *extra]

    def step(self, name, *extra):
        """Run one step and return (exit code, output, error text)."""
        done = subprocess.run(self.argv(name, *extra), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env}, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def ok(self, name, *extra, code=0):
        """Run a step and require its exit code; return its output."""
        got, out, err = self.step(name, *extra)
        self.assertEqual(got, code, out + err)
        return out + err

    def head(self):
        """Return where the project branch is on the bare origin."""
        return self.run_git(self.origin, "rev-parse", "project/demo")


class SameAsTheDriver(StepHarness):
    """A three-item project run step by step ends where the driver's run of it ends."""

    def summary(self, status):
        """Return what both paths must agree on."""
        items = {name: (one["state"], one["attempts"], one["agent_runs"], bool(one["commit"]), one["reason"])
                 for name, one in status["items"].items()}
        totals = status["totals"]
        return items, totals["sessions"], totals["tokens"], status["incomplete"], status["stopped"]["reason"]

    def test_three_items_end_in_the_driver_states(self):
        self.set_plan({"W002": "fail"})
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertIn("W002: failed (stand-in fail)", self.ok("run", "--item", "W002", code=1))
        self.ok("run", "--item", "W003")
        self.assertIn("W003 cannot run now (merged)", self.ok("run", "--item", "W003", code=2))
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
        self.assertEqual(steps.get("runs"), {})


class Refusals(StepHarness):
    """Each step refuses what the driver would not do, and the project branch does not move for it."""

    def setUp(self):
        """Start the project."""
        super().setUp()
        self.ok("start")
        self.start = self.head()

    def refused(self, words, *argv):
        """Require the step to exit 2 with the words and leave the project branch where it was."""
        self.assertIn(words, self.ok(*argv, code=2))
        self.assertEqual(self.head(), self.start)

    def test_an_item_whose_dependency_has_not_merged_is_refused(self):
        self.ok("tip")
        self.refused("W002 cannot run now (waiting); items that can: W001, W003", "run", "--item", "W002")

    def test_an_item_before_the_tip_is_checked_is_refused(self):
        self.refused("has not been checked green", "run", "--item", "W001")
        self.assertNotIn("session W001", self.events_seen())

    def test_no_check_can_be_replaced_from_the_step_command_line(self):
        for flag in ("--gate-check", "--preflight", "--backlog-check", "--agent-command"):
            done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_step.py"), "run", "--item", "W001",
                                   flag, "true"], capture_output=True, text=True, check=False, timeout=60)
            self.assertEqual(done.returncode, 2, flag)
            self.assertIn("unrecognized arguments", done.stderr)

    def test_a_changed_approval_stops_the_project_and_later_runs_are_refused(self):
        self.ok("tip")
        with open(os.path.join(self.project, "approval.json"), encoding="utf-8") as handle:
            approval = json.load(handle)
        write(self.project, "approval.json", json.dumps({**approval, "note": "changed"}))
        self.assertIn("approval.json changed after the run began", self.ok("run", "--item", "W001", code=1))
        self.refused("the project is stopped (approval.json changed", "run", "--item", "W003")
        write(self.project, "approval.json", json.dumps(approval))  # a person puts the approved file back
        self.assertIn("resumed:", self.ok("resume"))
        self.ok("run", "--item", "W003")
        self.assertEqual(self.states()["W003"], "merged")

    def test_a_status_edited_between_steps_stops_the_next_step(self):
        self.ok("tip")
        with open(os.path.join(self.project, "status.json"), "a", encoding="utf-8") as handle:
            handle.write(" ")
        self.assertIn("status.json changed outside the driver", self.ok("run", "--item", "W001", code=1))
        self.assertNotIn("session W001", self.events_seen())

    @unittest.skipUnless(hasattr(signal, "SIGINT") and os.name != "nt", "sends SIGINT to a step")
    def test_a_second_run_of_a_running_item_is_refused(self):
        self.ok("tip")
        self.set_plan({"W001": "slow"})
        first = subprocess.Popen(self.argv("run", "--item", "W001"), env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: first.poll() is None and first.kill())
        for _ in range(600):
            if os.path.exists(self.marker):
                break
            time.sleep(0.1)
        self.refused("W001 is already running in another project_step.py run", "run", "--item", "W001")
        first.send_signal(signal.SIGINT)
        first.communicate(timeout=120)
        self.assertEqual(self.status().get("runs"), {})


class TipAndRepair(StepHarness):
    """A red tip registers one repair item, which runs as an item; resume clears a stop and checks again."""

    def test_a_red_tip_is_repaired_by_its_repair_item(self):
        self.set_plan({"W001": "break", "R001": "repair"})
        self.ok("start")
        self.ok("tip")
        self.assertIn("W001: failed", self.ok("run", "--item", "W001", code=1))
        self.assertIn("repair item R001 registered", self.ok("tip", code=1))
        self.assertIn("has not run yet", self.ok("tip", code=2))
        self.assertIn("W003 cannot run now", self.ok("run", "--item", "W003", code=2))
        self.ok("run", "--item", "R001")
        self.assertIn("tip: green", self.ok("tip"))
        self.assertEqual(self.states()["R001"], "merged")


class BesideEachOther(StepHarness):
    """Two items run at once: one lock around each write, so neither run's record is lost."""

    def test_two_runs_at_once_keep_both_records(self):
        self.ok("start")
        self.ok("tip")
        runs = [subprocess.Popen(self.argv("run", "--item", item), env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for item in ("W001", "W003")]
        for one in runs:
            one.communicate(timeout=300)  # reads both pipes, so neither run blocks on a full one
        codes = sorted(one.returncode for one in runs)
        status = self.status()
        self.assertEqual(codes, [0, 1])  # deliveries are serial: the second finds the project branch moved
        self.assertEqual(sorted(status["items"][name]["state"] for name in ("W001", "W003")), ["merged", "parked"])
        self.assertEqual(status["totals"]["sessions"], 2)
        self.assertEqual(status["totals"]["tokens"], 30)
        self.assertTrue(all(len(status["items"][name]["session_ids"]) == 1 for name in ("W001", "W003")))
        self.assertEqual(status.get("runs"), {})


if __name__ == "__main__":
    unittest.main()
