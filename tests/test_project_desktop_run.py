"""B3: a session runs the driver itself; when its background command ends before the driver, status then resume."""
import os
import re
import signal
import subprocess
import sys
import time
import unittest

from helpers import SCRIPTS
import test_project_run
from test_project_run import kill_tree

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

AGENT_SHELL = {"CLAUDECODE": "1", "AI_AGENT": "claude-code", "CLAUDE_CODE_CHILD_SESSION": "1"}  # the Bash tool's
SKILL = os.path.join(os.path.dirname(SCRIPTS), "skills", "idea-to-pr")  # SKILL.md and its references


class DesktopRun(test_project_run.ProjectHarness):
    """start, status, resume and finish run in an agent's shell, as the idea-to-pr session runs them."""

    def agent_driver(self, name):
        """Run a driver command in an agent's shell and return (exit code, output, error text)."""
        done = subprocess.run(self.command(name), capture_output=True, text=True, check=False, timeout=300,
                              env={**os.environ, **self.env, **AGENT_SHELL})
        return done.returncode, done.stdout, done.stderr

    def end_background_command(self, driver):
        """End the driver as a tool ends a background command at its time limit: its whole process group."""
        if hasattr(os, "killpg"):
            os.killpg(driver.pid, signal.SIGTERM)
        else:
            kill_tree(driver.pid)
        driver.communicate(timeout=60)

    def test_a_run_whose_background_command_ended_mid_item_is_resumed_and_delivers_the_remaining_items(self):
        self.set_plan({"W001": "merge", "W002": "slow"})
        options = {"start_new_session": True} if hasattr(os, "killpg") else {}
        driver = subprocess.Popen(self.command("start"), env={**os.environ, **self.env, **AGENT_SHELL},
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options)
        self.addCleanup(lambda: driver.poll() is None and driver.kill())
        for _ in range(3000):  # a hosted Windows runner needs minutes for W001
            if os.path.exists(self.marker) or driver.poll() is not None:
                break
            time.sleep(0.1)
        self.assertTrue(os.path.exists(self.marker), "the stand-in never reached the slow item")
        session = self.status()["session"]["pid"]
        self.end_background_command(driver)
        kill_tree(session)
        for _ in range(100):
            if not project_run.alive(session):
                break
            time.sleep(0.1)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "running", "W003": "waiting", "W004": "ready",
                                         "W005": "waiting"})
        code, out, err = self.agent_driver("status")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"W002\b.*running")
        self.set_plan({})
        code, out, err = self.agent_driver("resume")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertEqual(self.events_seen().count("branch_pushed W002"), 1)
        for item in ("W003", "W004", "W005"):
            self.assertIn(f"session {item}", self.events_seen())
        code, out, err = self.agent_driver("finish")
        self.assertEqual(code, 0, out + err)

    def test_the_skill_has_the_session_run_approve_then_lead_the_project_through_the_steps_and_finish(self):
        whole = []
        for part in (SKILL, os.path.join(SKILL, "references")):
            for name in sorted(os.listdir(part)):
                if name.endswith(".md"):
                    with open(os.path.join(part, name), encoding="utf-8") as handle:
                        whole.append(handle.read())
        text = " ".join(" ".join(whole).split())
        self.assertNotIn("You do not run it", text)
        self.assertNotIn("You never run `approve`", text)
        step = 'python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py"'
        for words in ("Run `approve` yourself", "permission prompt", "read `[plugin scripts path]/../skills/project-lead/SKILL.md`",
                      "`run --item [W00N]` as a background command", f"{step} finish`",
                      "Do not start the driver's own loop, `project_run.py start`",
                      "open and merge the final pull request"):
            self.assertIn(words, text)
        self.assertNotIn('scripts/project_run.py" start', text)


if __name__ == "__main__":
    unittest.main()
