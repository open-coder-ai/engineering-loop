"""B2: a person's step (approve, accept, unpark) from inside the agent app, allowed at the app's own permission prompt.

The plugin's hook answers ask for the step and records a one-use grant for its exact command line; the step runs in an
agent's shell only on a fresh, unused grant that names its own command line; no session writes the grant file.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script
import test_check_backlog
import test_project_unpark

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402

MODES_THAT_ASK = ("auto", "default", "acceptEdits", "plan")
MODES_WITHOUT_PROMPT = ("bypassPermissions", "dontAsk", None, "")
AGENT = test_project_unpark.AGENT


class Hook(unittest.TestCase):
    """The hook sends a step to the person's prompt only where a prompt is assured, and never allows it itself."""

    def setUp(self):
        """Give the hook its own loop folder and a plain working folder."""
        home, work = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(work.cleanup)
        self.home, self.work = home.name, os.path.realpath(work.name)
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": ""}

    def answer(self, command, mode="auto", tool="Bash", tool_input=None):
        """Send a pre-tool hook event and return the parsed answer, or None when the hook is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.work, "session_id": "s-1",
                   "tool_use_id": "toolu_1", "tool_input": tool_input or {"command": command}}
        if mode is not None:
            payload["permission_mode"] = mode
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def grant(self):
        """Return the grant record on disk, or None."""
        return person_step.read_grant(os.path.join(self.home, person_step.GRANT_NAME))[1]

    def test_each_step_asks_in_auto_and_default_and_records_a_grant(self):
        for command, step in (("python3 ../scripts/project_run.py unpark --item W002 --repo .", "unpark"),
                              ("python3 project_run.py accept --repo .", "accept"),
                              ("python check_backlog.py approve demo --by Dev", "approve"),
                              ("sudo -u me python3 project_run.py unpark --item W002", "unpark"),
                              ("bash -c 'python3 project_run.py unpark --item W002'", "unpark"),
                              ("python3 project_run.py clear-session --item W002 --repo .", "clear-session"),
                              ("python3 project_run.py resume --lift-stop --repo .", "resume"),
                              ("python3 project_run.py resume --repo . --lift-stop", "resume"),
                              ("python3 -m check_backlog approve demo --by Dev", "approve")):
            for mode in MODES_THAT_ASK:
                said = self.answer(command, mode)
                self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "ask", (command, mode))
                self.assertIn(f"a person's step ({'check_backlog.py' if step == 'approve' else 'project_run.py'} "
                              f"{step})", said["permissionDecisionReason"])
                record = self.grant()
                self.assertEqual((record["tool_use_id"], record["session_id"]), ("toolu_1", "s-1"))
                self.assertTrue(record["step"].endswith(step))
                self.assertLess(time.time() - record["granted_at"], 60)

    def test_the_prompt_names_the_item(self):
        said = self.answer("python3 project_run.py unpark --item W007 --repo prod")
        self.assertIn("parked item W007 in repo prod", said["permissionDecisionReason"])

    def test_the_prompt_names_the_launch_cleared_and_the_stop_lifted(self):
        said = self.answer("python3 project_run.py clear-session --item W007 --repo prod")
        self.assertIn("left for item W007 in repo prod", said["permissionDecisionReason"])
        said = self.answer("python3 project_run.py resume --lift-stop --repo prod")
        self.assertIn("lift the stop you made in repo prod", said["permissionDecisionReason"])

    def test_a_mode_without_a_prompt_is_denied_and_no_grant_is_written(self):
        for mode in MODES_WITHOUT_PROMPT:
            said = self.answer("python3 project_run.py unpark --item W002", mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)
            self.assertIn("no prompt is assured", said["permissionDecisionReason"])
            self.assertIsNone(self.grant())

    def test_the_hook_never_answers_allow(self):
        commands = ("python3 project_run.py unpark --item W002", "python3 project_run.py accept",
                    "python3 check_backlog.py approve demo --by Dev", "python3 project_run.py status", "echo hi")
        for command in commands:
            for mode in (*MODES_THAT_ASK, *MODES_WITHOUT_PROMPT):
                said = self.answer(command, mode) or {}
                self.assertNotEqual(said.get("permissionDecision"), "allow", (command, mode))
                self.assertNotEqual((said.get("hookSpecificOutput") or {}).get("permissionDecision"), "allow")

    def test_what_is_no_step_is_left_alone(self):
        for command in ("python3 project_run.py status", "python3 check_backlog.py check demo", "echo unpark",
                        "python3 project_run.py resume --repo .", "python3 project_run.py resume",
                        "python3 project_step.py resume --lift-stop",
                        "python3 -c 'print(1)' project_run.py unpark", "grep project_run.py unpark notes.md"):
            self.assertIsNone(self.answer(command), command)
        self.assertIsNone(self.grant())

    def test_a_step_whose_words_the_shell_still_changes_or_two_steps_are_refused(self):
        for command in ("python3 project_run.py unpark --item $ITEM", "python3 project_run.py unpark --item `x`",
                        "python3 project_run.py accept && python3 project_run.py unpark --item W002"):
            said = self.answer(command)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", command)
        self.assertIsNone(self.grant())

    def test_a_sessions_write_to_the_grant_file_is_refused(self):
        grant = os.path.join(self.home, person_step.GRANT_NAME)
        used = os.path.join(self.home, person_step.USED_NAME)
        for command in (f"echo '{{}}' > {grant}", f"cp /etc/hostname {grant}", f"rm {used}", f"mv x {grant}",
                        f"python3 -c \"open('{grant}', 'w').write('{{}}')\"", f"tee {grant} < x"):
            said = self.answer(command)
            self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "deny", command)
            self.assertIn("person-step-grant", said["permissionDecisionReason"])
        for tool, key in (("Write", "file_path"), ("Edit", "file_path")):
            said = self.answer("", tool=tool, tool_input={key: grant, "content": "{}"})
            self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "deny", tool)


class Unpark(test_project_unpark.Unpark):
    """unpark runs in an agent's shell only on a fresh, unused grant for its own command line."""

    WORDS = ["unpark", "--item", "W002", "--repo"]

    def give(self, words=None, age=0):
        """Record a grant as the hook does, for these words (default: this test's unpark), granted age seconds ago."""
        with mock.patch.dict(os.environ, AGENT):
            person_step.write_grant("project_run.py", words or [*self.WORDS, self.repo], os.getcwd(),
                                    "python3 project_run.py unpark", "toolu_1", "s-1")
            path = person_step.grant_path()
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            record["granted_at"] -= age
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(record, handle)

    def refused(self, needle):
        """Run unpark in an agent's shell and show it is refused for the reason given, and the item stays parked."""
        code, out = self.unpark(AGENT)
        self.assertEqual(code, 2, out)
        self.assertIn("unpark is for a person's own terminal, or the app's permission prompt", out)
        self.assertIn(needle, out)
        self.resume()
        self.assertEqual(self.states()["W002"], "parked")

    def test_a_matching_fresh_grant_lets_unpark_run_in_an_agents_shell_once(self):
        self.give()
        code, out = self.unpark(AGENT)
        self.assertEqual(code, 0, out)
        self.assertIn("accepted W002's tests lock", out)
        with mock.patch.dict(os.environ, AGENT):
            self.assertFalse(os.path.exists(person_step.grant_path()))
            self.assertTrue(os.path.exists(person_step.grant_path(person_step.USED_NAME)))
        self.resume()
        self.assertEqual(self.states()["W002"], "merged", self.status["items"]["W002"]["reason"])

    def test_a_used_grant_does_not_serve_again(self):
        self.give()
        self.assertEqual(self.unpark(AGENT)[0], 0)
        code, out = self.unpark(AGENT)  # refused on the grant, before the item's state is read
        self.assertEqual(code, 2, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)

    def test_a_missing_grant_refuses(self):
        self.refused("no grant from the app's permission prompt is waiting")

    def test_a_stale_grant_refuses(self):
        self.give(age=person_step.GRANT_SECONDS + 1)
        self.refused("not from the last 10 minutes")

    def test_a_grant_for_another_command_line_refuses_and_stays(self):
        self.give(words=["unpark", "--item", "W003", "--repo", self.repo])
        self.refused("the waiting grant is for another command line")
        with mock.patch.dict(os.environ, AGENT):
            self.assertTrue(os.path.exists(person_step.grant_path()))

    def test_a_grant_for_another_folder_refuses(self):
        with mock.patch.dict(os.environ, AGENT):
            person_step.write_grant("project_run.py", [*self.WORDS, self.repo], self.repo, "x", "t", "s")
        self.refused("the waiting grant is for another command line")


class Approve(test_check_backlog.Approval):
    """approve runs in an agent's shell only on the person's grant for its own command line."""

    def test_a_grant_lets_approve_run_in_an_agents_shell_and_without_one_it_refuses(self):
        folder = self.build()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = {**test_check_backlog.PERSON, "CLAUDECODE": "1", "ENGINEERING_LOOP_HOME": home.name}
        code, out = self.approve(folder, env=env)
        self.assertEqual(code, 1, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)
        with mock.patch.dict(os.environ, env):
            person_step.write_grant("check_backlog.py", ["approve", folder, "--by", "Dev"], os.getcwd(), "x", "t", "s")
        code, out = self.approve(folder, env=env)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(folder, "approval.json")))
        os.remove(os.path.join(folder, "approval.json"))
        code, out = self.approve(folder, env=env)
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))


class Accept(unittest.TestCase):
    """accept in an agent's shell refuses with no grant and names the prompt; the grant check comes first."""

    def test_accept_without_a_grant_names_the_prompt(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        out = io.StringIO()
        import project_run  # noqa: E402 - after the path is set
        with mock.patch.dict(os.environ, {**AGENT, "ENGINEERING_LOOP_HOME": home.name}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = project_run.main(["accept", "--repo", home.name])
        self.assertEqual(code, 2, out.getvalue())
        self.assertIn("Choose Allow".lower(), out.getvalue().lower())


def load_tests(loader, tests, pattern):
    """Run only the tests these classes define: the fixtures' own tests run in their own modules."""
    suite = unittest.TestSuite()
    for case in (Hook, Unpark, Approve, Accept):
        suite.addTests(case(name) for name in sorted(vars(case)) if name.startswith("test"))
    return suite

if __name__ == "__main__":
    unittest.main()
