"""ES-10 follow-up: `dry_run.py clean --failed-too` is a person's step: an Allow prompt, refused with no person."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, bashed, run_script
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
from helpers import person_only  # noqa: E402

MODES_THAT_ASK = ("auto", "default", "acceptEdits", "plan")
MODES_WITHOUT_PROMPT = ("bypassPermissions", "dontAsk", None, "")
COMMAND = f"python3 {bashed(SCRIPTS)}/dry_run.py clean /work/sandbox --failed-too"  # the plugin's own script


class TheHook(unittest.TestCase):
    """The hook asks for the step where a prompt is assured, refuses it elsewhere, and ignores a plain clean."""

    def setUp(self):
        """Give the hook its own loop folder."""
        home, work = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(work.cleanup)
        self.home, self.work = home.name, os.path.realpath(work.name)

    def answer(self, command, mode):
        """Send a pre-tool hook event and return its parsed answer, or None when the hook is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.work, "session_id": "s-1",
                   "tool_use_id": "toolu_1", "tool_input": {"command": command}}
        if mode is not None:
            payload["permission_mode"] = mode
        env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": ""}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def test_failed_too_asks_in_every_mode_that_asks_and_names_the_sandbox(self):
        for mode in MODES_THAT_ASK:
            said = self.answer(COMMAND, mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "ask", mode)
            self.assertIn("remove the dry-run sandbox /work/sandbox although its last report failed",
                          said["permissionDecisionReason"])

    def test_failed_too_is_refused_where_no_prompt_is_assured(self):
        for mode in MODES_WITHOUT_PROMPT:
            said = self.answer(COMMAND, mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)

    def test_a_plain_clean_is_no_step(self):
        self.assertIsNone(self.answer("python3 ../scripts/dry_run.py clean /work/sandbox", "auto"))

    def test_the_step_is_in_the_list_the_docs_must_name(self):
        self.assertIn("clean", person_step.STEPS["dry_run.py"])
        self.assertEqual(person_step.FLAGGED["clean"], ("--failed-too",))
        self.assertIn("clean --failed-too", person_step.WHAT)


class TheScript(Sandbox):
    """In an agent's shell the script runs it only on the grant; an abbreviated flag is no way round it."""

    def setUp(self):
        """Start a dry run whose report failed."""
        self.begin()
        self.assertEqual(self.report()[0], 1)

    def test_an_agents_shell_without_a_grant_is_refused_and_the_sandbox_stays(self):
        env = {**self.person, "CLAUDECODE": "1", person_step.SESSION_ENV: "s-1"}
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, "--failed-too", env=env)
        self.assertEqual(code, 1, out + err)
        self.assertIn("clean --failed-too is for a person's own terminal, or the app's permission prompt", out)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_fresh_grant_for_its_own_line_lets_an_agents_shell_remove_it_once(self):
        env = {**self.person, "CLAUDECODE": "1", person_step.SESSION_ENV: "s-1"}
        words = ["clean", self.sandbox, "--failed-too"]
        with mock.patch.dict(os.environ, env):
            person_step.write_grant("dry_run.py", words, os.getcwd(), "python3 dry_run.py clean", "toolu_1", "s-1")
        code, out, err = run_script("dry_run.py", *words, env=env)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_an_abbreviation_of_the_flag_is_not_accepted(self):
        env = {**self.person, "CLAUDECODE": "1"}
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, "--failed", env=env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    @person_only
    def test_a_persons_own_terminal_still_removes_it(self):
        own_terminal = {**self.person, "CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, "--failed-too", env=own_terminal)
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(self.sandbox))


if __name__ == "__main__":
    unittest.main()
