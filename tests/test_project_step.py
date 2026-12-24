"""Tests for project_step.py: the driver's own steps, one per call, run beside each other against the stand-ins."""
import contextlib
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import MODELS, MODEL_FLAGS, PY, SCRIPTS, write
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_step  # noqa: E402
import project_sync  # noqa: E402
import project_trust  # noqa: E402
from helpers import person_only  # noqa: E402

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
        rc = f"{PY} {self.rc_script} "
        overrides = write(self.tmp, "overrides.json", json.dumps({
            "backlog_check": rc + self.rc, "preflight": rc + self.rc, "gate_check": rc + self.gate_rc,
            "agent_command": self.agent_command}))
        self.wrapper = write(self.tmp, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))

    def argv(self, name, *extra, models=MODEL_FLAGS):
        """Return the command line of one step, run through the test wrapper (with the person's model answer)."""
        return [sys.executable, self.wrapper, name, "--repo", self.prod, *models, *extra]

    def step(self, name, *extra, models=MODEL_FLAGS):
        """Run one step and return (exit code, output, error text)."""
        done = subprocess.run(self.argv(name, *extra, models=models), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env}, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def ok(self, name, *extra, code=0, models=MODEL_FLAGS):
        """Run a step and require its exit code; return its output."""
        got, out, err = self.step(name, *extra, models=models)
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
        self.ok("finish", code=1)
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


class ModelChoice(StepHarness):
    """The person's model answers are mandatory: refused when missing, recorded, carried into every session."""

    ANSWER = ["--model-explore", "haiku", "--model-write", "sonnet", "--model-review", "opus",
              "--model-lead", "fable"]

    def setUp(self):
        """Build the sandbox, with a session command that logs the prompt it is started with."""
        super().setUp()
        self.prompts = os.path.join(self.tmp, "prompts.log")
        agent = self.agent_command.split()[1]
        logger = write(self.tmp, "logger.py", "import subprocess, sys\n"
                       f"open({self.prompts!r}, 'a').write(sys.argv[2] + '\\n')\n"
                       "sys.exit(subprocess.run([sys.executable, *sys.argv[1:]]).returncode)\n")
        path = os.path.join(self.tmp, "overrides.json")
        with open(path, encoding="utf-8") as handle:
            over = json.load(handle)
        over["agent_command"] = f"{PY} {logger} {agent} __PROMPT__ __MODE__"
        write(self.tmp, "overrides.json", json.dumps(over))

    def recorded(self):
        """Return the answers status.json holds."""
        with open(os.path.join(self.project, "status.json"), encoding="utf-8") as handle:
            return json.load(handle)["models"]

    def test_start_with_no_answer_is_refused_in_one_line_and_creates_nothing(self):
        code, out, err = self.step("start", models=[])
        self.assertEqual(code, 2, out + err)
        self.assertRegex(err, r"^error: no model chosen for the explore, write, review, lead groups")
        self.assertEqual(err.strip().count("\n"), 0)
        self.assertFalse(os.path.exists(os.path.join(self.project, "status.json")))

    def test_start_with_two_of_three_answers_is_refused(self):
        code, _, err = self.step("start", "--model-explore", "haiku", "--model-write", "sonnet", models=[])
        self.assertEqual(code, 2)
        self.assertIn("review, lead groups", err)

    def test_the_agents_shortcut_does_not_set_the_lead_and_start_is_refused(self):
        code, _, err = self.step("start", "--model-agents", "sonnet", models=[])
        self.assertEqual(code, 2)
        self.assertIn("no model chosen for the lead group", err)

    def test_the_answers_are_recorded_and_every_session_prompt_carries_them(self):
        self.ok("start", models=self.ANSWER)
        self.assertEqual(self.recorded(), {"explore": "haiku", "write": "sonnet", "review": "opus", "lead": "fable"})
        self.ok("tip", models=[])
        self.ok("run", "--item", "W001", models=[])
        with open(self.prompts, encoding="utf-8") as handle:
            sessions = handle.read().splitlines()
        self.assertTrue(sessions)
        for prompt in sessions:
            self.assertTrue(prompt.endswith(
                "--model-explore haiku --model-write sonnet --model-review opus --model-lead fable"), prompt)

    def test_resume_with_no_flags_uses_the_recorded_answers(self):
        self.ok("start", models=self.ANSWER)
        self.ok("resume", models=[])
        self.assertEqual(self.recorded(), {"explore": "haiku", "write": "sonnet", "review": "opus", "lead": "fable"})
        self.ok("tip", models=[])
        self.ok("run", "--item", "W001", models=[])
        with open(self.prompts, encoding="utf-8") as handle:
            self.assertIn("--model-write sonnet", handle.read())

    def test_resume_with_a_flag_replaces_that_group_in_the_record(self):
        self.ok("start", models=self.ANSWER)
        self.ok("resume", "--model-review", "sonnet", models=[])
        self.assertEqual(self.recorded(), {"explore": "haiku", "write": "sonnet", "review": "sonnet", "lead": "fable"})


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
        for step in (["run", "--item", "W001"], ["finish"], ["tip"], ["start"], ["resume"]):
            for flag in ("--gate-check", "--preflight", "--backlog-check", "--agent-command"):
                done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_step.py"), *step, flag, "true"],
                                      capture_output=True, text=True, check=False, timeout=60)
                self.assertEqual(done.returncode, 2, (step, flag))
                self.assertIn("unrecognized arguments", done.stderr)

    def test_a_step_pointed_at_another_home_is_refused(self):
        self.ok("tip")
        env = {**os.environ, **self.env, "ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "elsewhere")}
        done = subprocess.run(self.argv("run", "--item", "W001"), capture_output=True, text=True, check=False,
                              env=env, timeout=300)
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("missing or was changed outside the driver", done.stdout + done.stderr)
        self.assertNotIn("session W001", self.events_seen())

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
        self.assertIn("stop requested: the runs of W001", self.driver("stop")[1])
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
        said = [one.communicate(timeout=300) for one in runs]  # reads both pipes, so neither run blocks on a full one
        codes = sorted(one.returncode for one in runs)
        status = self.status()
        states = sorted(status["items"][name]["state"] for name in ("W001", "W003"))
        # Deliveries are serial. Either the second found the project branch moved under it and parked, or the first
        # was delivered before the second recorded its base, and both merged: no other end is a legitimate one.
        self.assertIn((codes, states), (([0, 1], ["merged", "parked"]), ([0, 0], ["merged", "merged"])), said)
        self.assertEqual(status["totals"]["sessions"], 2)
        self.assertEqual(status["totals"]["tokens"], 30)
        self.assertTrue(all(len(status["items"][name]["session_ids"]) == 1 for name in ("W001", "W003")))
        self.assertEqual(status.get("runs"), {})


class ReviewHarness(StepHarness):
    """A started project with its tip checked, and a run in the background to act beside."""

    def setUp(self):
        """Start the project and check its tip."""
        super().setUp()
        self.ok("start")
        self.ok("tip")

    def background(self, item):
        """Start a run of the item in the background; return the process once its session has started."""
        process = subprocess.Popen(self.argv("run", "--item", item), env={**os.environ, **self.env},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        for _ in range(600):
            if os.path.exists(self.marker) and self.session_of(item):
                return process
            time.sleep(0.1)
        self.fail("the session never started")

    def session_of(self, item):
        """Return the pid of the item's live session as its run recorded it, or None."""
        with open(os.path.join(self.project, "status.json"), encoding="utf-8") as handle:
            return ((json.load(handle).get("runs") or {}).get(item, {}).get("session") or {}).get("pid")

    def gone(self, pid):
        """Say whether the process has ended within a few seconds."""
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.05)
        return False


class Review(ReviewHarness):
    """The orchestrator's review of 61424aa: each blocking finding as it was reproduced."""

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_status_edited_during_a_run_is_never_adopted(self):
        self.set_plan({"W003": "slow"})
        first = self.background("W003")
        path = os.path.join(self.project, "status.json")
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        status["items"]["W001"]["state"] = "merged"
        status["totals"]["sessions"] = -50
        write(self.project, "status.json", json.dumps(status, indent=2) + "\n")
        out, err = first.communicate(timeout=120)  # the next heartbeat save finds the edit
        self.assertEqual(first.returncode, 1, out + err)
        self.assertIn("status.json changed outside the driver", out)
        status = self.status()
        self.assertEqual(status["items"]["W001"]["state"], "ready")
        self.assertEqual(status["totals"]["sessions"], 1)
        self.ok("resume")
        self.ok("tip")
        self.assertIn("W002 cannot run now (waiting)", self.ok("run", "--item", "W002", code=2))
        self.assertNotIn("session W002", self.events_seen())

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_sigterm_to_a_run_ends_its_session(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        session = self.session_of("W001")
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=120)
        self.assertEqual(first.returncode, 130)
        self.assertTrue(self.gone(session), "the item session outlived its run")
        self.assertEqual(self.status().get("runs"), {})

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_session_left_alive_blocks_resume_and_a_second_run(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        session = self.session_of("W001")
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        first.kill()  # SIGKILL: no handler runs, the session lives on
        first.communicate(timeout=60)
        self.assertIn("still running", self.ok("resume", code=2))  # the driver's one-session check refuses
        self.assertIn("W001 is already running", self.ok("run", "--item", "W001", code=2))
        self.assertIn("items are still running (W001)", self.ok("finish", code=2))
        self.assertEqual(self.events_seen().count("session W001"), 1)

    def test_two_runs_at_the_last_session_of_the_budget_start_only_one(self):
        write(self.project, "status.json", "")  # a fresh start with a budget of one session
        os.remove(os.path.join(self.project, "status.json"))
        self.run_git(self.prod, "push", "-q", "origin", ":project/demo")
        self.run_git(self.prod, "branch", "-q", "-D", "project/demo")
        self.write_project(Budget="per item [80] agent runs · project [1] sessions · [none] tokens · [none] hours")
        self.ok("start")
        self.ok("tip")
        runs = [subprocess.Popen(self.argv("run", "--item", item), env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for item in ("W001", "W004")]  # write_project restored the five-item backlog
        outs = [one.communicate(timeout=300) for one in runs]
        self.assertEqual(self.status()["totals"]["sessions"], 1, outs)
        self.assertEqual(sum(line.startswith("session ") for line in self.events_seen()), 1)
        self.assertTrue(any("the project budget of 1 sessions is reached" in out for out, _ in outs), outs)


STUBBORN = """import json, os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a session that does not end when asked: only the kill ends it
world = json.load(open(os.environ["WORLD"]))
open(world["events"], "a").write("session stubborn\\n")
open(world["marker"], "w").write("x")
time.sleep(120)
"""


class RoundTwo(ReviewHarness):
    """The orchestrator's second review, of 6c9288e: one test per finding, each as it was reproduced."""

    def patched(self, code):
        """Run the next steps with `code` run first: a fault put exactly where the review found the window."""
        with open(self.wrapper, encoding="utf-8") as handle:
            text = handle.read()
        last = "sys.exit(project_step.main())"
        plain, self.wrapper = self.wrapper, write(self.tmp, "patched.py", text.replace(last, code + "\n" + last))
        return plain

    def restart(self, **changes):
        """Start the project again from nothing, with these preflight lines."""
        os.remove(os.path.join(self.project, "status.json"))
        self.run_git(self.prod, "push", "-q", "origin", ":project/demo")
        self.run_git(self.prod, "branch", "-q", "-D", "project/demo")
        self.write_project(**changes)
        self.ok("start")
        self.ok("tip")

    def end(self, process):
        """End a background run and wait for it."""
        process.send_signal(signal.SIGINT)
        process.communicate(timeout=120)

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_the_driver_neither_resumes_nor_finishes_beside_a_live_run(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        self.ok("run", "--item", "W003")  # it ends while W001 runs on: the one session slot is empty again
        self.assertIsNone(self.status()["session"])
        for command in ("resume", "finish"):
            code, out, err = self.driver(command)
            self.assertEqual(code, 2, out + err)
            self.assertIn("items are still running (W001)", err)
        self.assertIn("items are still running (W001)", self.ok("resume", code=2))
        self.assertIn("items are still running (W001)", self.ok("finish", code=2))
        self.assertEqual(self.events_seen().count("session W001"), 1)
        self.end(first)

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_run_killed_before_it_recorded_its_session_leaves_no_room_for_a_second_one(self):
        self.set_plan({"W001": "slow"})
        plain = self.patched(  # SIGKILL right after the session's launch, before the status names the session
            "import os, signal\nreal_join = project_run.join_job\n"
            "def join_job(process):\n"
            "    if 'agent.py' in str(process.args):\n"
            "        os.kill(os.getpid(), signal.SIGKILL)\n"
            "    return real_join(process)\n"
            "project_run.join_job = join_job")
        self.assertEqual(self.step("run", "--item", "W001")[0], -signal.SIGKILL)
        self.wrapper = plain
        marks = glob.glob(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run", "*", "W001.session.json"))
        self.assertEqual(len(marks), 1)
        with open(marks[0], encoding="utf-8") as handle:
            session = json.load(handle)["session"]["pid"]
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        self.assertIsNone(self.session_of("W001"))  # the record is missing, as in the review
        self.assertEqual(self.status()["totals"]["sessions"], 1)  # and the session is counted all the same
        self.assertIn("W001 is already running", self.ok("run", "--item", "W001", code=2))
        self.assertIn("items are still running (W001)", self.ok("resume", code=2))
        self.assertIn("items are still running (W001)", self.ok("finish", code=2))
        self.assertEqual(self.driver("resume")[0], 2)
        self.assertEqual(self.events_seen().count("session W001"), 1)
        os.killpg(session, signal.SIGKILL)  # the orphan ended: the item runs again, and no person is needed
        self.assertTrue(self.gone(session))
        self.set_plan({})
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertEqual(self.states()["W001"], "merged")

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_two_runs_inside_a_token_budget_both_proceed(self):
        self.restart(Budget="per item [80] agent runs · project [80] sessions · [1000] tokens · [none] hours")
        self.set_plan({"W001": "slow"})
        first = self.background("W001")  # its session has reported nothing yet
        self.ok("run", "--item", "W004")  # write_project restored the five-item backlog
        self.assertEqual(self.states()["W004"], "merged")
        self.assertIsNone(self.status()["stopped"])
        self.end(first)

    def test_tip_records_the_commit_the_suite_ran_on(self):
        tested = self.head()
        self.run_git(self.prod, "checkout", "-q", "-B", "outside", "origin/project/demo")
        write(self.prod, "OUTSIDE.txt", "x")
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "outside change")
        push = ["git", "-C", self.prod, "push", "-q", "origin", "outside:refs/heads/project/demo"]
        plain = self.patched(  # the branch moves after the suite ran and before the tip is recorded
            "import subprocess\nreal_suite = project_run.suite_state\n"
            "def suite_state(ctx, status, tip=None):\n"
            "    failing = real_suite(ctx, status, tip)\n"
            f"    subprocess.run({push!r}, check=True)\n"
            "    return failing\n"
            "project_run.suite_state = suite_state")
        self.ok("tip")
        self.wrapper = plain
        self.assertNotEqual(self.head(), tested)
        self.assertEqual(self.status()["tip_green"][0], tested)
        self.assertIn("has not been checked green since it moved", self.ok("run", "--item", "W001", code=2))
        self.assertNotIn("session W001", self.events_seen())

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_second_sigterm_does_not_abort_the_kill(self):
        agent = write(self.tmp, "stubborn.py", STUBBORN)
        with open(os.path.join(self.tmp, "overrides.json"), encoding="utf-8") as handle:
            over = json.load(handle)
        write(self.tmp, "overrides.json", json.dumps({**over, "agent_command": f"{PY} {agent} __PROMPT__"
                                                                             " __MODE__"}))
        first = self.background("W001")
        session = self.session_of("W001")
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        first.send_signal(signal.SIGTERM)
        time.sleep(1)  # inside the grace the session is given before it is killed
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=120)
        self.assertEqual(first.returncode, 130)
        self.assertTrue(self.gone(session), "the item session outlived its run")
        self.assertEqual(self.status().get("runs"), {})

    def test_an_internal_error_exits_2_says_so_and_stops_the_project(self):
        plain = self.patched("def broken(status, item):\n    raise RuntimeError('boom')\n"
                             "project_run.item_prompt = broken")
        code, out, err = self.step("run", "--item", "W001")
        self.wrapper = plain
        self.assertEqual(code, 2, out + err)
        self.assertIn("error: internal error (RuntimeError: boom)", err)
        self.assertEqual(self.status()["stopped"]["reason"], "internal error: RuntimeError: boom")
        self.assertIn("the project is stopped (internal error: RuntimeError: boom)",
                      self.ok("run", "--item", "W003", code=2))
        self.assertEqual(self.events_seen(), [])


PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}  # a person's own terminal
AGENT_SHELL = {**PERSON, "CLAUDECODE": "1"}
KILL_AT_MARK = """import os, signal
real_write = project_run.write_atomic
def write_atomic(path, text):
    real_write(path, text)
    if path.endswith('.session.json') and {words!r} in text:
        os.kill(os.getpid(), signal.SIGKILL)
project_run.write_atomic = write_atomic"""


class RoundThree(ReviewHarness):
    """The orchestrator's third review, of afa6b38: one test per finding, each as it was reproduced."""

    patched = RoundTwo.patched
    end = RoundTwo.end

    def shell(self, who, *argv):
        """Run a project_run.py command in a person's own terminal or an agent's shell; return (code, output)."""
        done = subprocess.run(self.command(*argv), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env, **who}, timeout=300)
        return done.returncode, done.stdout + done.stderr

    def killed_at(self, words):
        """Run W001 with its run killed the moment its marker holds the words; return the marker's path."""
        self.set_plan({"W001": "slow"})
        plain = self.patched(KILL_AT_MARK.format(words=words))
        self.assertEqual(self.step("run", "--item", "W001")[0], -signal.SIGKILL)
        self.wrapper = plain
        for _ in range(600 if "null" not in words else 0):  # the session that was launched has read its plan
            if os.path.exists(self.marker):
                break
            time.sleep(0.1)
        self.set_plan({})
        marks = glob.glob(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run", "*", "W001.session.json"))
        self.assertEqual(len(marks), 1)
        return marks[0]

    def refused_everywhere(self):
        """Require run, resume and finish to refuse beside W001's launch, naming the person's step and no file to
        delete, and no second session of W001 to have started."""
        self.assertIn("W001 is already running", self.ok("run", "--item", "W001", code=2))
        for step in ("resume", "finish"):
            refusal = self.ok(step, code=2)
            self.assertIn("items are still running (W001)", refusal)
            self.assertIn("a person runs project_run.py clear-session --item W001 --repo", refusal)
            self.assertNotIn("delete", refusal)
        self.assertEqual(self.driver("resume")[0], 2)
        self.assertEqual(self.events_seen().count("session W001"), 1)

    @person_only
    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_deleted_marker_hides_no_live_session_and_clear_session_refuses_while_it_lives(self):
        mark = self.killed_at('"session": {')  # the marker names the session; the status does not yet
        with open(mark, encoding="utf-8") as handle:
            session = json.load(handle)["session"]["pid"]
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        self.assertIsNone(self.session_of("W001"))
        os.remove(mark)  # what the review did in the real home: the launch is on record all the same
        self.refused_everywhere()
        code, out = self.shell(AGENT_SHELL, "clear-session", "--item", "W001")
        self.assertEqual(code, 2, out)
        self.assertIn("clear-session is for a person's own terminal, or the app's permission prompt", out)
        code, out = self.shell(PERSON, "clear-session", "--item", "W001")
        self.assertEqual(code, 2, out)
        self.assertIn(f"the session of W001 (process {session}) is still alive", out)
        self.refused_everywhere()
        os.killpg(session, signal.SIGKILL)
        self.assertTrue(self.gone(session))
        code, out = self.shell(PERSON, "clear-session", "--item", "W001")
        self.assertEqual(code, 0, out)
        self.assertIn("cleared: the session launch of W001 is closed on record", out)
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertEqual(self.states()["W001"], "merged")
        self.assertEqual(self.events_seen().count("session W001"), 2)

    @person_only
    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_launch_cut_off_with_its_marker_deleted_is_refused_until_a_person_clears_it(self):
        os.remove(self.killed_at('"session": null'))  # killed as the launch began: no session is named anywhere
        self.assertEqual(self.events_seen().count("session W001"), 0)
        self.assertIn("W001 is already running", self.ok("run", "--item", "W001", code=2))
        self.assertIn("project_run.py clear-session --item W001", self.ok("resume", code=2))
        self.assertEqual(self.events_seen().count("session W001"), 0)
        code, out = self.shell(PERSON, "clear-session", "--item", "W001")
        self.assertEqual(code, 0, out)
        self.assertIn("no process was recorded for it", out)
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertEqual(self.states()["W001"], "merged")

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_signal_while_the_session_is_launched_still_ends_the_session(self):
        self.set_plan({"W001": "slow"})
        launched = os.path.join(self.tmp, "launched")
        plain = self.patched(  # SIGTERM arrives after the session exists and before the launch has returned
            "import os, signal, subprocess\nreal_popen = subprocess.Popen\n"
            "def popen(argv, *args, **kwargs):\n"
            "    process = real_popen(argv, *args, **kwargs)\n"
            "    if 'agent.py' in str(argv):\n"
            f"        open({launched!r}, 'w').write(str(process.pid))\n"
            "        os.kill(os.getpid(), signal.SIGTERM)\n"
            "    return process\n"
            "subprocess.Popen = popen")
        code, out, err = self.step("run", "--item", "W001")
        self.wrapper = plain
        with open(launched, encoding="utf-8") as handle:
            session = int(handle.read())
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        self.assertEqual(code, 130, out + err)
        self.assertTrue(self.gone(session), "the item session outlived the run that said it had ended it")
        self.assertEqual(self.status().get("runs"), {})
        self.ok("resume")  # nothing of the launch is left on record

    @person_only
    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_stop_a_person_made_is_lifted_only_by_the_person(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        self.assertEqual(self.shell(PERSON, "stop")[0], 0)
        self.assertIn("stopped: a stop request was left by a person", self.ok("run", "--item", "W003", code=1))
        self.end(first)
        self.assertTrue(self.status()["person_stop"])
        for step in ("resume", "finish"):
            refusal = self.ok(step, code=2)
            self.assertIn("a person stopped the project", refusal)
            self.assertIn("project_run.py resume --lift-stop --repo", refusal)
            code, out = self.shell(AGENT_SHELL, step)
            self.assertEqual(code, 2, out)
            self.assertIn("a person stopped the project", out)
        code, out = self.shell(AGENT_SHELL, "resume", "--lift-stop")
        self.assertEqual(code, 2, out)
        self.assertIn("resume is for a person's own terminal, or the app's permission prompt", out)
        self.assertTrue(self.status()["person_stop"])
        self.assertIn("a person stopped the project", self.ok("run", "--item", "W003", code=2))
        self.assertNotIn("session W003", self.events_seen())
        code, out = self.shell(PERSON, "resume", "--lift-stop")
        self.assertEqual(code, 0, out)
        self.assertNotIn("session W003", self.events_seen())  # lifting the stop runs no item
        self.assertNotIn("person_stop", self.status())
        self.set_plan({})
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--item", "W003")
        self.assertEqual(self.states()["W003"], "merged")

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_stop_an_agent_left_is_resumed_by_the_agent(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        self.assertEqual(self.shell(AGENT_SHELL, "stop")[0], 0)
        self.assertIn("stopped: a stop request was left; needed", self.ok("run", "--item", "W003", code=1))
        self.end(first)
        self.assertNotIn("person_stop", self.status())
        self.ok("resume")
        self.assertIsNone(self.status()["stopped"])


class RoundFour(RoundThree):
    """The orchestrator's fourth review, of 1641760: a person's stop stays until that person lifts it."""

    test_a_deleted_marker_hides_no_live_session_and_clear_session_refuses_while_it_lives = None  # RoundThree's own
    test_a_launch_cut_off_with_its_marker_deleted_is_refused_until_a_person_clears_it = None
    test_a_signal_while_the_session_is_launched_still_ends_the_session = None
    test_a_stop_a_person_made_is_lifted_only_by_the_person = None
    test_a_stop_an_agent_left_is_resumed_by_the_agent = None

    def still_stopped(self):
        """Require every step to refuse on the person's stop, and no session of W003 to have started."""
        self.assertTrue(self.status()["person_stop"])
        for step in (["resume"], ["tip"], ["run", "--item", "W003"], ["finish"]):
            self.assertIn("a person stopped the project", self.ok(*step, code=2), step)
        self.assertNotIn("session W003", self.events_seen())

    def lifted(self):
        """Lift the stop as the person and require the lead to carry on."""
        code, out = self.shell(PERSON, "resume", "--lift-stop")
        self.assertEqual(code, 0, out)
        self.set_plan({})
        self.ok("resume")

    @person_only
    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_an_agents_stop_request_never_replaces_a_persons(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        self.assertEqual(self.shell(PERSON, "stop")[0], 0)
        self.assertEqual(self.shell(AGENT_SHELL, "stop")[0], 0)  # the agent's own request, left over the person's
        self.assertIn("stopped: a stop request was left by a person", self.ok("run", "--item", "W003", code=1))
        self.end(first)
        self.still_stopped()
        self.lifted()

    @person_only
    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_later_stop_never_removes_a_persons_stop(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        session = self.session_of("W001")
        self.assertEqual(self.shell(PERSON, "stop")[0], 0)
        self.ok("run", "--item", "W003", code=1)  # the person's stop is on record while W001 runs on
        self.set_plan({"W001": "park"})
        os.killpg(session, signal.SIGKILL)  # W001's next session parks it: a later stop, made by a step
        out, err = first.communicate(timeout=300)
        self.assertEqual(first.returncode, 1, out + err)
        self.assertEqual(self.states()["W001"], "parked")
        self.assertNotIn("by a person", self.status()["stopped"]["reason"])
        self.still_stopped()
        self.lifted()
        self.assertIsNone(self.status()["stopped"])


class Usage(unittest.TestCase):
    """The scripts' command lines: the exit codes are stated, and an option is only its exact word."""

    def test_an_abbreviated_option_of_a_persons_step_is_no_option(self):
        for script, words in (("project_run.py", ["resume", "--lift"]), ("project_run.py", ["resume", "--lift-s"]),
                              ("project_run.py", ["clear-session", "--it", "W001"]),
                              ("project_run.py", ["unpark", "--ite", "W001"]),
                              ("project_run.py", ["accept", "--rep", "."]),
                              ("check_backlog.py", ["approve", "demo", "--b", "Dev"]),
                              ("project_step.py", ["run", "--ite", "W001"])):
            done = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *words],
                                  capture_output=True, text=True, check=False, timeout=60, env={**os.environ, **PERSON})
            self.assertEqual(done.returncode, 2, (script, words, done.stdout))
            self.assertIn("unrecognized arguments" if "--lift" in words[1] or script == "project_run.py"
                          and words[0] == "accept" else "required", done.stderr, (script, words))

    """The step's usage text states its whole exit code contract."""

    def test_the_usage_names_exit_130(self):
        for words in (["-h"], ["run", "-h"], ["resume", "-h"]):
            done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_step.py"), *words],
                                  capture_output=True, text=True, check=False, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("130 interrupted", " ".join(done.stdout.split()), words)


class Budget(unittest.TestCase):
    """budget_stop and session_usd with sessions that run now: reserved under the lock, the cap exact."""

    def ctx(self, cap, per_session):
        """Return a context with a project usd cap and a per-session one (either None)."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return {"cfg": {"limits": {"sessions": None, "tokens": None, "hours": None}, "usd_cap": cap,
                        "session_limits": {"turns": None, "usd": per_session}}, "sessions_dir": folder}

    def status(self, pid, flying, usd=0.0):
        """Return a status with one session launched and not yet reported, its run the process `pid`."""
        return {"totals": {"sessions": 1, "sessions_measured": 0, "sessions_costed": 0, "usd": usd, "tokens": None},
                "runs": {"W001": {"pid": pid, "start": project_run.start_time(pid), "flying": flying}}}

    def test_a_live_session_holds_exactly_what_it_was_given(self):
        ctx, status = self.ctx(3.0, 2.0), self.status(os.getpid(), 2.0)
        project_run.budget_stop(ctx, status)  # 1 usd is left beside it: a second run proceeds
        self.assertEqual(project_run.session_usd(ctx, status), 1.0)  # and is given that, not the per-session 2
        with self.assertRaises(project_run.NotNow):  # nothing is left beside it: refused, the project not stopped
            project_run.budget_stop(self.ctx(2.0, 2.0), status)

    def test_with_no_per_session_cap_the_live_session_holds_all_that_is_left(self):
        with self.assertRaises(project_run.NotNow):
            project_run.budget_stop(self.ctx(10.0, None), self.status(os.getpid(), 10.0))

    def test_a_session_whose_run_is_gone_is_unreported_as_before(self):
        with self.assertRaises(project_run.Stopped) as stop:
            project_run.budget_stop(self.ctx(10.0, None), self.status(999999999, 10.0))
        self.assertIn("did not report its cost", stop.exception.reason)
        ctx = self.ctx(None, None)
        ctx["cfg"]["limits"]["tokens"] = 1000.0
        with self.assertRaises(project_run.Stopped) as stop:
            project_run.budget_stop(ctx, self.status(999999999, 0.0))
        self.assertIn("did not report its tokens", stop.exception.reason)
        project_run.budget_stop(ctx, self.status(os.getpid(), 0.0))  # a live one reports when it ends


class Markers(unittest.TestCase):
    """The per-item session marker: what a next step finds when the status holds no record."""

    def test_a_launch_that_never_finished_blocks_the_item_until_a_person_removes_the_marker(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        ctx = {"sessions_dir": folder}
        project_run.session_mark(ctx, "W001", launching=True)  # the run was killed here: a session may have started
        self.assertEqual(project_run.live_runs({}, ctx), ["W001"])
        with self.assertRaises(project_run.Refused) as refusal:
            project_run.refuse_live(ctx, {}, "resume")
        self.assertIn("W001.session.json"[4:], str(refusal.exception))
        os.remove(os.path.join(folder, "W001.session.json"))
        self.assertEqual(project_run.live_runs({}, ctx), [])

    def test_a_launch_on_record_blocks_the_item_after_its_marker_is_deleted(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        ctx = {"sessions_dir": folder, "state": os.path.join(folder, "p.state.json")}
        project_run.session_mark(ctx, "W001", launching=True, session_id="s-1")
        os.remove(os.path.join(folder, "W001.session.json"))  # deleted from the home: the hash record still has it
        self.assertEqual(project_run.live_runs({}, ctx), ["W001"])
        with self.assertRaises(project_run.Refused) as refusal:
            project_run.refuse_live(ctx, {}, "resume")
        self.assertIn("a person runs project_run.py clear-session --item W001", str(refusal.exception))
        self.assertNotIn("delete", str(refusal.exception))
        project_run.session_mark(ctx, "W001")  # the launch is over: closed in the record too
        self.assertEqual(project_run.live_runs({}, ctx), [])

    def test_a_marker_of_a_session_that_ended_blocks_nothing(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        write(folder, "W001.session.json", json.dumps({"run": {"pid": 999999999}, "session": {"pid": 999999999}}))
        self.assertEqual(project_run.live_runs({}, {"sessions_dir": folder}), [])


class Locks(unittest.TestCase):
    """The project lock: never two holders, even when a stale lock is broken under contention."""

    def test_three_processes_never_hold_the_lock_at_once(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        lock, inside = os.path.join(folder, "p.lock"), os.path.join(folder, "inside")
        write(folder, "p.lock", json.dumps({"pid": 999999999, "start": "gone", "at": "x"}))  # left by a dead driver
        script = write(folder, "contend.py", f"""import os, sys, time
sys.path.insert(0, {SCRIPTS!r})
import project_sync
ctx = {{"lock": {lock!r}}}
for _ in range(25):
    project_sync.hold(ctx)
    try:
        os.close(os.open({inside!r}, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        sys.exit("two holders")
    time.sleep(0.002)
    os.remove({inside!r})
    project_sync.run.drop_lock(ctx)
""")
        procs = [subprocess.Popen([sys.executable, script], stderr=subprocess.PIPE, text=True) for _ in range(3)]
        errors = [proc.communicate(timeout=120)[1] for proc in procs]
        self.assertEqual([proc.returncode for proc in procs], [0, 0, 0], errors)


    def test_a_breaker_windows_is_still_deleting_is_waited_for_not_an_error(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        lock = write(folder, "p.lock", "stale")
        with mock.patch.object(project_run.os, "open", side_effect=PermissionError(13, "Permission denied")):
            self.assertIsNone(project_run.break_stale(lock, "stale"))
        self.assertTrue(os.path.exists(lock), "nothing is removed without the breaker")

    def refused(self, system, call):
        """Run a lock call on a scratch lock as on this system name, `call` refusing with PermissionError."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        ctx = {"lock": os.path.join(folder, "p.lock")}
        denied = PermissionError(13, "Access is denied")
        with mock.patch.object(project_run.os, call, side_effect=denied) as made, \
                mock.patch.object(project_run.time, "sleep"), mock.patch.object(os, "name", system):
            try:
                project_run.take_lock(ctx)
            except (PermissionError, project_run.Refused) as error:
                return str(error), made.call_count
        return "", made.call_count

    def test_a_link_windows_refuses_is_tried_again_and_at_the_end_the_refusal_says_access_denied(self):
        said, calls = self.refused("nt", "link")
        self.assertEqual(calls, 40)
        self.assertIn("permission denied (Access is denied) on every try", said)

    def test_a_link_refused_on_another_system_is_an_error_at_once(self):
        self.assertEqual(self.refused("posix", "link"), ("[Errno 13] Access is denied", 1))

    def test_a_lock_whose_delete_a_reader_holds_up_on_windows_is_removed_after_it(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        ctx = {"lock": os.path.join(folder, "p.lock")}
        project_run.take_lock(ctx)
        real, calls = os.remove, []

        def held_once(path):
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError(13, "Access is denied")
            real(path)

        with mock.patch.object(os, "remove", held_once), mock.patch.object(os, "name", "nt"):
            project_run.drop_lock(ctx)
        self.assertEqual((len(calls), os.path.exists(ctx["lock"])), (2, False))

    def test_a_lock_released_since_it_was_refused_is_tried_again(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        ctx, real, calls = {"lock": os.path.join(folder, "p.lock")}, project_run.take_lock, []

        def refused_once(ctx):
            """Refuse as take_lock does on a live holder, which then lets go before the caller looks again."""
            calls.append(1)
            if len(calls) == 1:
                raise project_run.Refused("another driver (process 1) holds the lock for this project")
            return real(ctx)

        with mock.patch.object(project_run, "take_lock", refused_once), mock.patch.object(project_sync, "WAIT", 0):
            project_sync.hold(ctx)  # no lock file is there: before, this read as no live holder and raised
        self.assertEqual(len(calls), 2)
        self.assertTrue(project_run.holder_alive(project_run.read_json(ctx["lock"])))
        project_run.drop_lock(ctx)


@unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
class SignalWindows(unittest.TestCase):
    """A termination signal anywhere from a session's launch to the release of the project lock: the session is on
    its item's record and ended, its run's lock let go, and no later write of the step waits on its own lock."""

    TRIES = 50
    LAUNCH = ("launched", "marked", "joined")  # after Popen returns, in the marker's write, in join_job
    LOCK = ("unlocking", "unlocked")  # in the release of the project lock: before and after its file is removed

    def setUp(self):
        """A run's context with the step's own lock and signal handlers, and a session that sleeps until ended."""
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        handlers = {number: signal.getsignal(number) for number in project_step.SIGNALS}
        self.addCleanup(lambda: [signal.signal(number, handler) for number, handler in handlers.items()])
        self.sessions, self.window, self.armed, self.waits = [], None, False, []
        self.addCleanup(self.kill_all)
        real_popen, real_mark, real_join, real_drop = (project_run.subprocess.Popen, project_run.session_mark,
                                                       project_run.join_job, project_run.drop_lock)

        def popen(argv, *args, **kwargs):
            process = real_popen(argv, *args, **kwargs)
            if argv == self.argv:
                self.sessions.append(process)
                self.armed = True
                self.fire("launched")
            return process

        def session_mark(ctx, item, process=None, **kwargs):
            real_mark(ctx, item, process, **kwargs)
            if process is not None:
                self.fire("marked")

        def join_job(process):
            real_join(process)
            self.fire("joined")

        def drop_lock(ctx):
            self.fire("unlocking")
            real_drop(ctx)
            self.fire("unlocked")

        self.argv = [sys.executable, "-c", "import time; time.sleep(60)"]
        for name, value in (("session_mark", session_mark), ("join_job", join_job), ("drop_lock", drop_lock),
                            ("budget_stop", lambda ctx, status: None), ("check_plugin", lambda *a, **k: None),
                            ("session_usd", lambda ctx, status: 1.0), ("launch_mode", lambda *args: "strict"),
                            ("session_argv", lambda *args, **kwargs: self.argv), ("save", self.save),
                            ("count_session", lambda *args: None), ("check_state", lambda ctx: None),
                            ("project_seconds_left", lambda ctx, status: 60.0)):
            patcher = mock.patch.object(project_run, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(project_run.subprocess, "Popen", popen)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(project_sync, "LIMIT", 5)  # a wait on the lock fails the test, never hangs it
        patcher.start()
        self.addCleanup(patcher.stop)

    def kill_all(self):
        """End every session a try left alive, so a failing test leaves no process behind."""
        for process in self.sessions:
            if process.poll() is None:
                with contextlib.suppress(OSError):
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=30)

    def fire(self, window):
        """Send the step SIGTERM when the launch under test reaches the window; once per try."""
        if self.armed and window == self.window:
            self.armed = False
            os.kill(os.getpid(), signal.SIGTERM)

    @staticmethod
    def save(ctx, status, force=False):
        """Write as save does as far as the lock goes: under the project lock (run.synced)."""
        with project_run.synced(ctx, status):
            pass

    def context(self, tag):
        """Return a fresh run's context and status for one try, with the step's sync and handlers installed."""
        home = os.path.join(self.folder, tag)
        os.makedirs(home)
        ctx = {"lock": os.path.join(home, "project.lock"), "status": os.path.join(home, "status.json"),
               "state": None, "sessions_dir": os.path.join(home, "sessions"), "agent": "claude",
               "agent_command": None, "commands": [], "specs": home, "production": home,
               "cfg": {"permissions": "auto", "session_limits": {}, "stall_minutes": 0, "hours": 1},
               "killed": project_step.listen}
        project_sync.install(ctx, own=["W001"])
        project_step.listen()
        entry = {"state": "running", "elapsed": 0.0}
        status = {"items": {"W001": entry}, "models": MODELS, "totals": {"sessions": 0}, "runs": {"W001": {"pid": os.getpid()}}}
        return ctx, status, entry

    def cut_off(self, window, tag):
        """Run one launch with SIGTERM sent in the window; return what was left: session ids, live sessions, lock
        and the seconds the step's next write waited for the project lock."""
        ctx, status, entry = self.context(tag)
        self.window, self.armed = window, False
        with self.assertRaises(KeyboardInterrupt):
            project_run.run_session(ctx, status, "prompt", entry)
        self.assertFalse(self.armed, f"{window}: the signal was never sent")
        process = self.sessions[-1]
        begun = time.monotonic()
        try:
            with project_run.synced(ctx, status):  # the step's own finally, as in project_step.run_item
                pass
        except project_run.Refused:
            pass
        waited = time.monotonic() - begun
        return {"recorded": ctx["last_session"]["session_id"] in (entry.get("session_ids") or []),
                "alive": process.poll() is None, "session": status.get("session"),
                "lock": os.path.exists(ctx["lock"]), "waited": waited,
                "marker": glob.glob(os.path.join(ctx["sessions_dir"], "*" + project_run.MARK))}

    def tally(self, windows):
        """Cut TRIES launches off, the windows in turn; return the counts the item's done-when names."""
        found = {"unrecorded": 0, "alive": 0, "session left": 0, "lock left": 0, "marker left": 0, "waits over 5 s": 0}
        for number in range(self.TRIES):
            left = self.cut_off(windows[number % len(windows)], f"try-{number}")
            found["unrecorded"] += not left["recorded"]
            found["alive"] += left["alive"]
            found["session left"] += left["session"] is not None
            found["lock left"] += left["lock"]
            found["marker left"] += bool(left["marker"])
            found["waits over 5 s"] += left["waited"] > 5
            self.kill_all()
        return found

    def test_a_signal_between_the_launch_and_the_record_leaves_the_session_recorded_and_ended(self):
        self.assertEqual(self.tally(self.LAUNCH), dict.fromkeys(
            ("unrecorded", "alive", "session left", "lock left", "marker left", "waits over 5 s"), 0))

    def test_a_signal_while_the_lock_is_released_leaves_the_session_ended_and_no_wait(self):
        self.assertEqual(self.tally(self.LOCK[:1]), dict.fromkeys(
            ("unrecorded", "alive", "session left", "lock left", "marker left", "waits over 5 s"), 0))

    def test_a_signal_after_the_lock_file_is_removed_leaves_the_session_ended(self):
        self.assertEqual(self.tally(self.LOCK[1:]), dict.fromkeys(
            ("unrecorded", "alive", "session left", "lock left", "marker left", "waits over 5 s"), 0))

    def test_a_run_that_is_not_cut_off_records_its_session_and_lets_the_lock_go(self):
        ctx, status, entry = self.context("plain")
        self.argv = [sys.executable, "-c", "pass"]
        self.assertTrue(project_run.run_session(ctx, status, "prompt", entry))
        self.assertEqual(entry["session_ids"], [ctx["last_session"]["session_id"]])
        self.assertIsNone(status["session"])
        self.assertFalse(os.path.exists(ctx["lock"]))
        self.assertEqual(signal.getsignal(signal.SIGTERM), project_step.interrupted)  # the step's handler is back

    def test_a_signal_while_the_handlers_go_back_finds_every_handler_back(self):
        def stop(number, frame):
            raise KeyboardInterrupt
        for number in project_step.SIGNALS:
            signal.signal(number, stop)
        noted, real, sent = project_run.hold_signals(), signal.signal, []

        def put_back(number, handler):
            """Put one handler back, then send SIGINT the moment its own handler is back, the others not yet."""
            old = real(number, handler)
            if number == signal.SIGINT and not sent:
                sent.append(number)
                os.kill(os.getpid(), signal.SIGINT)
            return old

        with mock.patch.object(signal, "signal", put_back), self.assertRaises(KeyboardInterrupt):
            project_run.release_signals(noted)
        self.assertEqual(sent, [signal.SIGINT])
        self.assertEqual({number: signal.getsignal(number) for number in project_step.SIGNALS},
                         dict.fromkeys(project_step.SIGNALS, stop))  # none is left on the handler that only notes

    def test_a_lock_naming_this_process_is_its_own_and_a_lock_of_another_live_one_is_waited_on(self):
        ctx = {"lock": os.path.join(self.folder, "p.lock")}
        project_run.take_lock(ctx)  # left by a write of this process that a signal cut off before it let go
        begun = time.monotonic()
        project_sync.hold(ctx)
        self.assertLess(time.monotonic() - begun, 1)
        project_run.drop_lock(ctx)
        self.assertFalse(os.path.exists(ctx["lock"]))
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: other.poll() is None and (other.kill(), other.wait()))
        write(self.folder, "p.lock", json.dumps({"pid": other.pid, "start": project_run.start_time(other.pid)}))
        with mock.patch.object(project_sync, "LIMIT", 0.5), self.assertRaises(project_run.Refused):
            project_sync.hold(ctx)  # another live process's lock is still waited on, then refused


class Refresh(unittest.TestCase):
    """project_sync.refresh, unit by unit: the record check and the merge base."""

    def setUp(self):
        """A status and its record on disk, as a step left them."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.ctx = {"status": os.path.join(folder, "status.json"), "state": os.path.join(folder, "state.json"),
                    "status_md": os.path.join(folder, "status.md")}
        project_sync.install(self.ctx, own=["W001"])
        self.disk = {"items": {"W001": {"state": "running"}}, "totals": {"sessions": 3}}
        write(folder, "status.json", json.dumps(self.disk))
        files = {"status.json": [project_run.sha256(self.ctx["status"])]}
        write(folder, "state.json", json.dumps({"files": files, "by": self.ctx["writer"],
                                                "anchor": project_trust.anchor_of(self.disk)}))  # as save leaves it
        self.ctx["written"] = files

    def test_a_failed_write_never_adds_a_counter_twice(self):
        self.ctx["sync_base"] = {"items": {"W001": {"state": "running"}}, "totals": {"sessions": 1}}
        status = {"items": {"W001": {"state": "running"}}, "totals": {"sessions": 2}}  # this step added one
        project_sync.refresh(self.ctx, status)
        self.assertEqual(status["totals"]["sessions"], 4)
        project_sync.refresh(self.ctx, status)  # the write after the first refresh failed; the step writes again
        self.assertEqual(status["totals"]["sessions"], 4)

    def test_a_record_rewritten_since_this_step_wrote_it_stops(self):
        write(os.path.dirname(self.ctx["state"]), "state.json",
              json.dumps({"files": {"status.json": ["0" * 64]}, "by": self.ctx["writer"]}))
        with self.assertRaises(project_run.StateChanged):
            project_sync.refresh(self.ctx, None)


class RecordChain(unittest.TestCase):
    """The record as steps write it: a count and the hash of the record replaced, checked at every write."""

    def setUp(self):
        """A status saved by one step, and a second step beside it."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.folder = folder
        self.status = {"items": {"W001": {"state": "running", "agent_runs": 0}}, "approval": "a",
                       "totals": {"sessions": 1, "started_at": "t"}}
        self.one, self.two = self.step(), self.step()
        patch = mock.patch.object(project_run, "render", lambda status: "status\n")  # status.md is not under test
        patch.start()
        self.addCleanup(patch.stop)
        project_run.save(self.one, self.status)

    def step(self):
        """Return the context of one step process."""
        ctx = {name: os.path.join(self.folder, name) for name in ("status", "state", "status_md", "lock")}
        ctx.update(specs=self.folder, folder=self.folder, project_dir=self.folder)
        project_sync.install(ctx, own=["W001"])
        return ctx

    def record(self, **changes):
        """Edit the record in place, as someone outside the steps would."""
        with open(self.one["state"], encoding="utf-8") as handle:
            state = json.load(handle)
        write(self.folder, "state", json.dumps({**state, **changes}))

    def test_a_record_whose_by_was_altered_stops_the_next_write(self):
        self.record(by={"pid": 1, "start": "other"})
        with self.assertRaises(project_run.StateChanged) as stop:
            project_run.save(self.one, self.status)
        self.status["stopped"] = {"reason": stop.exception.reason, "needs": stop.exception.needs}
        project_run.save(self.one, self.status, force=True)  # as a step records its stop
        self.assertIn("changed outside the steps", project_run.read_json(self.one["status"])["stopped"]["reason"])

    def test_a_record_another_step_wrote_after_this_one_is_taken(self):
        other = json.loads(json.dumps(self.status))
        self.two["sync_base"] = json.loads(json.dumps(other))
        project_run.save(self.two, other)
        project_run.save(self.one, self.status)  # a later write, following this step's own: no stop
        seq = project_run.read_json(self.one["state"])["seq"]
        self.record(seq=seq + 1, by={"pid": 1, "start": "other"})  # the count moved on by hand: it follows no write
        with self.assertRaises(project_run.StateChanged):
            project_run.save(self.one, self.status)

    def test_a_record_made_to_fit_an_edited_status_fails_the_anchor_at_the_next_write(self):
        edited = json.loads(json.dumps(self.status))
        edited["items"]["W002"] = {"state": "merged", "agent_runs": 0}
        write(self.folder, "status", json.dumps(edited, indent=2) + "\n")
        with open(self.one["state"], encoding="utf-8") as handle:
            state = json.load(handle)
        state["files"]["status.json"] = [project_run.sha256(self.one["status"])]  # the hash forged, not the anchor
        other = self.step()  # a step that never wrote: it reads the record as it finds it
        other["sync_base"] = json.loads(json.dumps(self.status))
        write(self.folder, "state", json.dumps(state))
        with self.assertRaises(project_run.StateChanged) as stop:
            project_sync.refresh(other, json.loads(json.dumps(self.status)))
        self.assertIn("does not match the driver's record", stop.exception.reason)


LOCKING = """import hashlib, json, os, re, subprocess, sys
world = json.load(open(os.environ["WORLD"]))
item, base = re.search(r"--item (\\S+) --base (\\S+)", sys.argv[1]).groups()
open(world["events"], "a").write("session " + item + "\\n")
print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))
ID = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
git = lambda *a: subprocess.run(["git", *ID, *a], cwd=world["prod"], check=True, capture_output=True,
                                text=True).stdout.strip()
sys.path.insert(0, world["scripts"])
import loop_paths


def specs(*a):
    # an agent session's write to the specs repo, serialised as the loop's own writers are (the flock of loop_paths)
    held = loop_paths.take_lock(os.path.realpath(os.path.join(world["specs"], ".git")), a[0])
    try:
        return subprocess.run(["git", "-C", world["specs"], *ID, *a], check=True, capture_output=True)
    finally:
        os.close(held)
spec = next((os.path.join(world["folder"], n) for n in sorted(os.listdir(world["folder"]))
             if os.path.exists(os.path.join(world["folder"], n, "item.json"))
             and json.load(open(os.path.join(world["folder"], n, "item.json")))["item"] == item), None)
if spec is None:
    number = 1 + max([int(n.split("-")[0]) for n in os.listdir(world["folder"]) if re.match(r"\\d+-", n)] or [0])
    spec = os.path.join(world["folder"], "%03d-%s" % (number, item.lower()))
    os.makedirs(spec)
    approval = hashlib.sha256(open(os.path.join(world["folder"], "project", "approval.json"), "rb").read())
    json.dump({"item": item, "base": base, "approval": approval.hexdigest()}, open(os.path.join(spec, "item.json"), "w"))
    specs("add", "--", spec)
    specs("commit", "-q", "-m", "reserve", "--", spec)
branch = "loop/" + os.path.basename(spec)
git("fetch", "-q", "origin")
git("checkout", "-q", "-B", branch, "origin/" + base)
os.makedirs(os.path.join(world["prod"], "tests"), exist_ok=True)
lock = [sys.executable, os.path.join(world["scripts"], "check_tests_locked.py"), "lock", spec, "--task", "T01",
        "--also", "tests/test_w1.py", "--repo", world["prod"]]
env = dict(os.environ)
if item == "W001":
    open(os.path.join(world["prod"], "tests", "test_w1.py"), "w").write("assert True\\n")
elif item == "W002":  # adds a case to W001's locked test, the change approved by a person
    open(os.path.join(world["prod"], "tests", "test_w1.py"), "a").write("assert 2 == 2  # W002's case\\n")
    lock += ["--reason", "W002 adds a case", "--approved-by", "person:alice"]
    env.update(CLAUDECODE="", AI_AGENT="", CHOCK_AGENT_COMMIT="", ENGINEERING_LOOP_ITEM_SESSION="")
else:
    open(os.path.join(world["prod"], item + ".txt"), "w").write(item)
git("add", "-A")
git("commit", "-q", "-m", item)
if item in ("W001", "W002"):
    done = subprocess.run(lock, capture_output=True, text=True, env=env)
    if done.returncode:
        sys.exit("lock: " + done.stdout + done.stderr)
tip = git("rev-parse", "HEAD")
git("push", "-q", "origin", branch + ":refs/heads/" + branch)
open(os.path.join(spec, "verify.md"), "w").write("Commit verified: " + tip + "\\n")
specs("add", "-A", "--", spec)
specs("commit", "-q", "-m", "record " + item)
json.dump({"item": item, "state": "merged", "commit": tip, "reason": None}, open(os.path.join(spec, "result.json"), "w"))
"""


class ParkAndUnpark(StepHarness):
    """The lead's sequence after a park: the person unparks, the lead resumes and runs the item again."""

    def setUp(self):
        """Use a stand-in agent whose W002 changes W001's locked test with a person's approval."""
        super().setUp()
        with open(os.path.join(self.tmp, "world.json"), encoding="utf-8") as handle:
            world = json.load(handle)
        write(self.tmp, "world.json", json.dumps({**world, "scripts": SCRIPTS}))
        agent = write(self.tmp, "locking.py", LOCKING)
        with open(os.path.join(self.tmp, "overrides.json"), encoding="utf-8") as handle:
            over = json.load(handle)
        write(self.tmp, "overrides.json", json.dumps({**over, "agent_command": f"{PY} {agent} __PROMPT__"
                                                                             " __MODE__"}))
        self.ok("start")
        self.ok("tip")

    def person(self, *argv):
        """Run a project_run.py person's step in a person's own terminal; return (exit code, output)."""
        person = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
        done = subprocess.run(self.command(*argv), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env, **person}, timeout=300)
        return done.returncode, done.stdout + done.stderr

    def lead(self, *argv):
        """Run a project_step.py step in an agent's shell (the lead's); return (exit code, output)."""
        done = subprocess.run(self.argv(*argv), capture_output=True, text=True, check=False, timeout=300,
                              env={**os.environ, **self.env, "CLAUDECODE": "1"})
        return done.returncode, done.stdout + done.stderr

    @person_only
    def test_unpark_resume_and_run_deliver_the_parked_item_and_without_unpark_run_is_refused(self):
        self.ok("run", "--item", "W001")
        out = self.ok("run", "--item", "W002", code=1)
        self.assertIn("W002 is parked: changes an earlier item's locked test tests/test_w1.py", out)
        self.assertIn("project_run.py unpark --item W002", out)
        self.assertRegex(self.ok("run", "--item", "W002", code=2), "the project is stopped|needs a person's approval")
        self.assertTrue(self.status()["stopped"]["needs"].startswith("a person"), self.status()["stopped"])
        got, out = self.lead("resume")  # F-644-1: its change needs approval, so the lead never resumes around it
        self.assertEqual(got, 2, out)
        self.assertIn("needs a person's approval", out)
        self.assertIsNotNone(self.status()["stopped"])
        code, out = self.person("unpark", "--item", "W002")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.lead("resume")[0], 0)  # unparked: the park no longer stands, the lead goes on
        self.assertIsNone(self.status()["stopped"])
        self.ok("run", "--item", "W002")
        self.assertEqual(self.states()["W002"], "merged")
        self.assertEqual(self.head(), self.status()["items"]["W002"]["commit"])

    def agent(self, *argv):
        """Run a project_run.py step (the driver's own command line) in an agent's shell; return (code, output)."""
        done = subprocess.run(self.command(*argv), capture_output=True, text=True, check=False, timeout=300,
                              env={**os.environ, **self.env, "CLAUDECODE": "1"})
        return done.returncode, done.stdout + done.stderr

    @person_only
    def test_an_approval_park_is_not_gone_around_through_the_driver_resume_or_a_retry(self):
        """F-644-1, L2's recheck: `project_run.py resume`, then `retry`, then `run` must not re-run it with no person."""
        self.ok("run", "--item", "W001")
        self.ok("run", "--item", "W002", code=1)
        got, out = self.agent("resume")
        self.assertEqual(got, 2, out)
        self.assertIn("needs a person's approval", out)
        got, out = self.lead("retry", "--item", "W002")
        self.assertEqual(got, 2, out)
        self.assertIn("needs a person's approval", out)
        self.assertEqual(self.states()["W002"], "parked")
        code, out = self.person("unpark", "--item", "W002")  # the person's step: the way on opens
        self.assertEqual(code, 0, out)
        self.assertEqual(self.lead("resume")[0], 0)
        self.ok("run", "--item", "W002")
        self.assertEqual(self.states()["W002"], "merged")


if __name__ == "__main__":
    unittest.main()
