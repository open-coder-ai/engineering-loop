"""Tests for RD's mistake guard: in an item session, git commit --amend in the specs repo and on a loop branch is
refused; a person's own session and an item session's ordinary commits stay silent."""
import json
import os
import unittest

from helpers import run_script, write
from test_state_integrity import StateGateBase

AMEND = "git commit --amend in an item session"


def slash(path):
    """Return a path with forward slashes, as a command typed in Git Bash or cmd.exe on Windows names it."""
    return path.replace(os.sep, "/")


class Amend(StateGateBase):
    """The production repo on loop/001-export, its specs repo linked, a spec file staged in each repo."""

    def setUp(self):
        """Commit once on the loop branch and stage a change in both repos."""
        super().setUp()
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("[001] T01: export")
        write(self.repo, "src/export.py", "def export(): return 2\n")
        self.git("add", "-A")
        write(self.spec, "spec.md", "spec, changed\n")
        self.git("add", "-A", repo=self.specs)
        self.item_env = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}

    def hook(self, command, env):
        """Return the hook's refusal reason for a Bash command run from the production repo, or None when silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else None

    def test_an_item_session_may_not_amend_in_the_specs_repo(self):
        for command in (f"git -C {slash(self.specs)} commit --amend --no-edit",
                        f"git -C {slash(self.specs)} commit -q --amen -m lock",
                        f"git -C {slash(self.specs)} commit --amend=x"):
            with self.subTest(command=command):
                self.assertIn(AMEND, self.hook(command, self.item_env) or "")

    def test_an_item_session_may_not_amend_on_a_loop_branch(self):
        for command in ("git commit --amend -m tests", "git commit -a --amend --no-edit", "git commit -m x --am"):
            with self.subTest(command=command):
                self.assertIn(AMEND, self.hook(command, self.item_env) or "")

    def test_a_persons_own_session_may_amend(self):
        for command in (f"git -C {slash(self.specs)} commit --amend --no-edit", "git commit --amend -m tests"):
            with self.subTest(command=command):
                self.assertNotIn(AMEND, self.hook(command, self.env) or "")

    def test_an_item_sessions_ordinary_commits_are_silent(self):
        for command in (f'git -C {slash(self.specs)} commit -m "export 001: spec"',
                        "git commit -m '[001] T01: export again'", "git commit -m --amend",
                        "git commit --message --amend", "git commit -F msg.txt -- src/export.py"):
            with self.subTest(command=command):
                self.assertNotIn(AMEND, self.hook(command, self.item_env) or "")


if __name__ == "__main__":
    unittest.main()
