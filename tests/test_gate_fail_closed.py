"""Tests that the gate fails closed on every branch of a known repo, and when the saved links cannot be read."""
import io
import json
import os
import sys
import unittest
from unittest import mock

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS, run_script, write
from test_state_integrity import MARKER, StateGateBase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

FORCE = "an agent never forces a push"
PUSH = "git push -f origin HEAD:main"


class SavedLinks(base.Blind):
    """A2-1 and A2-2: saved links that cannot be read, or are the wrong shape, keep the repo known and say why."""

    BAD = ("not json", "﻿{}", "[]", '{"projects": []}', '{"projects": {"x": "y"}}', '{"default": 5}')

    def links(self, text):
        """Write the saved links file with this text and return the environment that reads it."""
        home = self.env["ENGINEERING_LOOP_HOME"]
        with open(os.path.join(home, "repos.json"), "w", encoding="utf-8") as handle:
            handle.write(text)
        return self.env

    def test_unreadable_links_refuse_a_force_push_powershell_and_a_commit_and_name_the_file(self):
        self.dirty()
        for text in self.BAD:
            env = self.links(text)
            self.assertIn(FORCE, self.hook(PUSH, env=env) or "", text)
            said = self.hook("git commit -am x", env=env) or ""
            self.assertIn("repos.json", said, text)
            self.assertNotIn("AttributeError", said, text)
            payload = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "cwd": self.repo,
                       "tool_input": {"command": "Write-Host hi"}}
            code, out, _ = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
            self.assertIn("not PowerShell", out, text)

    def test_unreadable_links_leave_ordinary_work_allowed(self):
        env = self.links("not json")
        for command in ("git status", "git log -1", "ls", "git diff"):
            self.assertIsNone(self.hook(command, env=env), command)
        self.assertIn("repos.json", self.hook("git push origin HEAD", env=env) or "")


class EveryBranch(base.Blind):
    """A2-5 and A2-6: on the project branch, the default one or a detached HEAD, what the gate cannot read refuses."""

    UNREAD = ("sh <<'END'\n" + PUSH + "\nEND", 'eval "$CMD"', "bash -c \"$X\"", "git push origin HEAD:$'main'")

    def places(self):
        """Yield after checking out each branch that is not a loop branch, a detached HEAD last."""
        for place in (["-b", "project/demo", "main"], ["main"], ["--detach", "HEAD"]):
            self.git("checkout", "-q", *place)
            yield place

    def test_powershell_and_unreadable_commands_are_refused_off_a_loop_branch(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "cwd": self.repo,
                   "tool_input": {"command": PUSH}}
        for place in self.places():
            code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
            self.assertIn("not PowerShell", out, (place, err))
            for command in self.UNREAD:
                self.assertIn("cannot read", self.hook(command) or "", (place, command))

    def test_ordinary_work_passes_off_a_loop_branch(self):
        for place in self.places():
            for command in ("git status", "git log --oneline -3", "git commit -m 'one\ntwo' --allow-empty",
                            "git fetch origin", "echo $HOME", "git push origin HEAD:refs/heads/project/demo"):
                said = self.hook(command) or ""
                self.assertNotIn("cannot read", said, (place, command))
                self.assertNotIn("not PowerShell", said, (place, command))

    def test_a_failure_while_judging_refuses_in_a_known_repo_on_any_branch(self):
        self.git("checkout", "-q", "main")
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                              "tool_input": {"command": "git status"}})
        said = io.StringIO()
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(loop_gate, "stdin_text", lambda: payload), \
                mock.patch.object(loop_gate, "judged", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdout", said):
            loop_gate.hook()
        loop_gate.known.cache_clear()
        self.assertIn("could not finish checking", said.getvalue())


class Detached(StateGateBase):
    """A2-7: the state files are refused on a detached HEAD too."""

    def test_the_state_files_are_refused_on_a_detached_head(self):
        self.git("checkout", "-q", "--detach", "HEAD")
        for target in self.targets():
            said = self.file_tool("Write", target) or {}
            self.assertIn(MARKER, said.get("permissionDecisionReason", ""), target)
            self.assertTrue(self.state_refused(f"echo x > {target}"), target)
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "notes.md")))
        write(self.repo, "notes.md", "x\n")


if __name__ == "__main__":
    unittest.main()
