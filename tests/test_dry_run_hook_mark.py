"""Tests for G3 part 2: a project dry run's report prints what the gate's hook saw of the driver's environment, and
checks that every hook call the gate counted in the production repo saw the item-session mark."""
import json
import os
import sys
import unittest
from unittest import mock

import test_dry_run_project as project
from helpers import SCRIPTS, run_script
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import loop_paths  # noqa: E402

CHECK = "every hook call the gate counted in the production repo on a loop branch saw the driver's item-session mark"


class HookMarkReport(Sandbox):
    """The stand-in run's hook calls, then the report (the project dry run's own steps, not its tests)."""

    setUp, driver, judge = project.ProjectDryRun.setUp, project.ProjectDryRun.driver, project.ProjectDryRun.judge
    delivered, fails = project.ProjectDryRun.delivered, project.ProjectDryRun.fails

    def marker(self):
        """Return the path of the hook's note in the dry run's loop home."""
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json")

    def test_G3_every_item_sessions_hook_saw_the_mark_and_the_report_prints_both_counts(self):
        self.delivered()
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertIn(f"pass  {CHECK}: 3 hook call(s); item-session mark: yes 3, no 0; specs repo: yes 3, no 0",
                      report)
        self.assertNotIn(self.specs, report.split("sandbox: ")[0])

    def test_G3_a_hook_call_without_the_mark_fails_the_report(self):
        self.delivered()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.production,
                   "tool_input": {"command": "git status"}}
        self.git(self.production, "checkout", "-q", "-B", "loop/009-person")
        env = {**self.env, "ENGINEERING_LOOP_SPECS": ""}
        code, _, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        out = self.fails(f"{CHECK}: 4 hook call(s); item-session mark: yes 3, no 1; specs repo: yes 3, no 1")
        self.assertIn("dry run: fail", out)

    def test_G3_no_note_from_the_hook_fails_the_report(self):
        self.delivered()
        os.remove(self.marker())
        self.fails(f"{CHECK}: the hook noted no call in the production repo on a loop branch")


class HookMarkShapes(unittest.TestCase):
    """A note in an odd shape fails the check and never stops the report."""

    def test_G3_an_odd_note_fails_the_check(self):
        home = self.enterContext(__import__("tempfile").TemporaryDirectory())
        root = os.path.realpath(home)
        for entry in ([1], {"calls": 2}, {"calls": 2, "item_session": {"yes": "x", "no": 0}},
                      {"calls": 1, "item_session": {"yes": 0, "no": 0}},
                      {"calls": 1, "item_session": {"yes": 1, "no": -1}}, "x"):
            with open(os.path.join(home, "hook-seen.json"), "w", encoding="utf-8") as handle:
                json.dump({"repos": {root: entry}}, handle)
            found = []
            with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home}), \
                    mock.patch.object(loop_paths, "production_root", return_value=root):
                dry_run.hook_marks(lambda what, passed, detail="": found.append((what, passed, detail)), home)
            self.assertEqual([(what, passed) for what, passed, _ in found], [(CHECK, False)], entry)


if __name__ == "__main__":
    unittest.main()
