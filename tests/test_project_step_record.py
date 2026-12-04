"""Tests that project_step.py start writes the driver's hash record in the loop's home before the project branch
exists, so the gate's project branch rule stays on for a project a step started once its specs files are removed."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS, run_script
from test_project_step import StepHarness

sys.path.insert(0, SCRIPTS)
import gate_records  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
