"""The two commands of the Claude Code hook file that judge an act, run by sh as the client runs them: Git Bash on
Windows, the system's shell elsewhere."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import helpers
from test_project_rules_act import PUSH, Fixture

PLUGIN = os.path.dirname(helpers.SCRIPTS)
with open(os.path.join(PLUGIN, "hooks", "claude-hooks.json"), encoding="utf-8") as _handle:
    HOOKS = json.load(_handle)["hooks"]


def command_of(event, script):
    """Return the one command of an event's entries that runs the script."""
    found = [hook["command"] for entry in HOOKS[event] for hook in entry["hooks"] if script in hook["command"]]
    assert len(found) == 1, (event, script, found)
    return found[0]


class ShellCommands(Fixture):
    """The gate's command and the rules command, as written."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="el-home-")
        self.addCleanup(helpers.rmtree, self.home)
        self.repo = self.make({"README.md": PUSH})

    def run_hook(self, script, name, **event):
        """Return (exit code, the parsed answer or None) of the hook file's command for one event."""
        event = {"session_id": "sh1", "hook_event_name": name, "cwd": self.repo, **event}
        env = {**os.environ, "CLAUDE_PLUGIN_ROOT": helpers.bashed(PLUGIN), "CLAUDE_PROJECT_DIR": self.repo,
               "ENGINEERING_LOOP_HOME": self.home}
        done = subprocess.run([helpers.SH, "-c", command_of(name, script)], input=json.dumps(event).encode(),
                              capture_output=True, check=False, env=env, cwd=self.repo)
        return done.returncode, json.loads(done.stdout) if done.stdout.strip() else None

    def bash(self, script, command, name="PreToolUse"):
        return self.run_hook(script, name, tool_name="Bash", tool_input={"command": command}, tool_use_id="u1")

    def test_the_rules_command_asks_a_push_to_main_and_is_silent_for_ls(self):
        self.assertEqual(self.bash("project_rules_hook.py", "ls"), (0, None))
        code, answer = self.bash("project_rules_hook.py", "git push origin main")
        self.assertEqual((code, answer["hookSpecificOutput"]["permissionDecision"]), (0, "ask"))
        code, answer = self.run_hook("project_rules_hook.py", "Stop", last_assistant_message="I did not push to main.")
        self.assertEqual(code, 0)
        self.assertIn("was not seen to run", answer["systemMessage"])

    def test_the_gate_command_is_silent_for_ls(self):
        self.assertEqual(self.bash("loop_gate.py", "ls"), (0, None))


if __name__ == "__main__":
    unittest.main()
