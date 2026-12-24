"""Through the hook: a code host's MCP write tools, and writes to the person's own agent settings."""
import json
import os
import tempfile

from helpers import run_script
from no_leak_case import NoLeakCase

SETTINGS = (".claude/settings.json", ".claude/settings.local.json", ".claude.json")


class Wired(NoLeakCase):
    """Refused in the judged repository; the same call passes elsewhere."""

    def setUp(self):
        """Give the person a home of their own, so no test reads or names the real one."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.env = {**self.env, "HOME": self.home, "USERPROFILE": self.home}

    def event(self, tool, given, cwd=None):
        """Return the refusal text for a tool call, or "" when the gate says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given, "cwd": cwd or self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def test_an_mcp_write_on_a_code_host_is_refused_and_a_read_passes(self):
        given = {"owner": "o", "repo": "r", "pullNumber": 5}
        self.assertIn("a person merges", self.event("mcp__github__merge_pull_request", given))
        self.assertIn("a person merges", self.event("mcp__0a1b__push_files", given))
        self.assertEqual(self.event("mcp__github__pull_request_read", given), "")
        self.assertEqual(self.event("mcp__github__merge_pull_request", given, cwd=self.plain), "")

    def test_a_file_tool_does_not_write_the_persons_agent_settings(self):
        for name in SETTINGS:
            target = os.path.join(self.home, *name.split("/"))
            for tool, given in (("Write", {"file_path": target, "content": "{}"}), ("Edit", {"file_path": target})):
                with self.subTest(tool=tool, name=name):
                    self.assertIn("a person changes them", self.event(tool, given))
                    self.assertEqual(self.event(tool, given, cwd=self.plain), "")

    def test_the_shell_does_not_write_them_either_and_reading_passes(self):
        for command in ("echo '{}' > ~/.claude/settings.json", "cp new.json ~/.claude.json",
                        "F=~/.claude/settings.local.json; echo '{}' > \"$F\"",
                        "git status && echo '{}' | tee ~/.claude/settings.json"):
            with self.subTest(command=command):
                self.assertIn("a person changes them", self.event("Bash", {"command": command}))
        for command in ("cat ~/.claude/settings.json", "ls ~/.claude"):
            with self.subTest(command=command):
                self.assertEqual(self.event("Bash", {"command": command}), "")

    def test_another_file_of_the_home_folder_is_not_held(self):
        given = {"file_path": os.path.join(self.home, ".claude", "notes.md"), "content": "x"}
        self.assertEqual(self.event("Write", given), "")
