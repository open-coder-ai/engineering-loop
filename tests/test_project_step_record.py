"""Tests that project_step.py start writes the driver's hash record in the loop's home before the project branch
exists, so the gate's project branch rule stays on for a project a step started once its specs files are removed."""
import glob
import json
import os
import signal
import sys
import unittest

from helpers import SCRIPTS, run_script
from test_project_step import AGENT_SHELL, PERSON, ReviewHarness, RoundThree, StepHarness

sys.path.insert(0, SCRIPTS)
import gate_records  # noqa: E402
from helpers import person_only  # noqa: E402

STEP = "project_step.py run"  # every refusal of the project branch rule names the step
MOVES = ("git push origin HEAD:project/demo", "git update-ref refs/heads/project/demo HEAD",
         "git branch -f project/demo HEAD")
FILES = ("approval.json", "status.json")


class StartedByAStep(StepHarness):
    """A project started by project_step.py: the record is in the loop's home, and the rule reads it."""

    def records(self):
        """Return the paths the gate looks for: the hash record and the lock, as gate_records names them."""
        return gate_records.project_records(self.folder, self.env["ENGINEERING_LOOP_HOME"])

    def answer(self, command):
        """Send one pre-tool hook event from the production repo; return the refusal's reason, or ''."""
        payload = {"session_id": "lead", "cwd": self.prod, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        if not out.strip():
            return ""
        answer = json.loads(out)["hookSpecificOutput"]
        return answer["permissionDecisionReason"] if answer["permissionDecision"] == "deny" else ""

    def remove_specs_files(self):
        """Take the two files the rule looks for out of the specs folder, and check that they are gone."""
        for name in FILES:
            path = os.path.join(self.project, name)
            if os.path.lexists(path):
                os.remove(path)
            self.assertFalse(os.path.lexists(path), name)

    def rule_is_on(self):
        for command in MOVES:
            self.assertIn(STEP, self.answer(command), command)
        self.assertNotIn(STEP, self.answer("git push origin HEAD:loop/001-export"))
        self.assertNotIn(STEP, self.answer("git log project/demo"))

    def test_start_writes_the_record_and_the_rule_stays_on_without_the_specs_files(self):
        self.assertFalse(os.path.exists(self.records()[0]))
        self.ok("start")
        self.assertTrue(os.path.isfile(self.records()[0]), "the hash record project_run.py start writes")
        with open(self.records()[0], encoding="utf-8") as record:
            self.assertIn("files", json.load(record))
        self.remove_specs_files()
        self.rule_is_on()

    def test_the_record_is_written_before_the_project_branch_exists(self):
        with open(self.rc, "w", encoding="utf-8") as out:
            out.write("1")  # the stand-in checks fail: start refuses and creates no project branch
        code, out, err = self.step("start")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.run_git(self.origin, "branch", "--list", "project/*"), "")
        self.assertEqual(self.run_git(self.prod, "branch", "--list", "project/*"), "")
        self.assertTrue(os.path.isfile(self.records()[0]))
        self.remove_specs_files()
        self.rule_is_on()

    def test_without_the_record_and_the_specs_files_the_rule_is_off(self):
        self.remove_specs_files()
        self.assertFalse(any(gate_records.present(path) for path in self.records()))
        self.assertNotIn(STEP, self.answer(MOVES[0]))


class TipAfterStart(StepHarness):
    """The first tip of a project names the items a run may start, as status.json then holds them."""

    def test_tip_straight_after_start_names_the_ready_items(self):
        self.ok("start")
        out = self.ok("tip")
        self.assertIn("items ready: W001, W003", out)
        self.assertNotIn("items ready: none", out)
        with open(os.path.join(self.project, "status.json"), encoding="utf-8") as saved:
            states = {name: item["state"] for name, item in json.load(saved)["items"].items()}
        self.assertEqual(states, {"W001": "ready", "W002": "waiting", "W003": "ready"})
        self.ok("run", "--item", "W001")
        self.assertIn("items ready: W002, W003", self.ok("tip"))


@unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
class LeadKilledDuringARun(ReviewHarness):
    """The live dry run's stop: the lead session was ended while W002 ran, and its run step and W002's session were
    killed with it. The status says running, the session's marker is left, and no process of the run is alive."""

    shell = RoundThree.shell

    def test_resume_recovers_alone_and_the_item_runs_again(self):
        self.ok("run", "--item", "W001")
        self.ok("tip")
        self.set_plan({"W002": "slow"})
        run = self.background("W002")
        session = self.session_of("W002")
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        run.kill()  # SIGKILL, as the lead's end did to its background command: the step cleans up nothing
        run.communicate()
        os.killpg(session, signal.SIGKILL)
        self.assertTrue(self.gone(session))
        self.set_plan({})
        marks = glob.glob(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run", "*", "W002.session.json"))
        self.assertEqual(len(marks), 1)  # left behind, as in the live run
        status = self.status()
        self.assertEqual((self.states()["W002"], status["session"]["pid"]), ("running", session))
        code, out = self.shell(AGENT_SHELL, "clear-session", "--item", "W002")
        self.assertEqual(code, 2, out)  # a person's step stays a person's
        self.assertIn("resumed:", self.ok("resume"))  # no record edited by hand, no person needed
        self.assertEqual(self.states()["W002"], "ready")  # resume reconciles the dead run: ready, a run may start it
        self.assertIn("items ready: W002, W003", self.ok("tip"))
        self.ok("run", "--item", "W002")
        self.assertEqual(self.states()["W002"], "merged")
        self.assertFalse(os.path.exists(marks[0]))  # the dead launch's marker went with the item's next session
        self.assertEqual(self.events_seen().count("session W002"), 2)
        self.assertEqual(self.status()["totals"]["sessions"], 3)  # the cut-off session stays counted

    @person_only
    def test_a_person_may_also_clear_the_dead_launch_first(self):
        self.set_plan({"W001": "slow"})
        run = self.background("W001")
        session = self.session_of("W001")
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        run.kill()
        run.communicate()
        os.killpg(session, signal.SIGKILL)
        self.assertTrue(self.gone(session))
        self.set_plan({})
        code, out = self.shell(PERSON, "clear-session", "--item", "W001")
        self.assertEqual(code, 0, out)
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertEqual(self.states()["W001"], "merged")


if __name__ == "__main__":
    unittest.main()
