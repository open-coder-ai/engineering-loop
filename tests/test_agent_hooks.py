"""EL-X2: the gate as a pre-tool hook in other agents: each hook file parses and runs only the gate, each agent's refusal
has the shape its documentation names, and a refused tool call in each agent's input shape is refused."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS, SH, file_url
from test_state_integrity import MARKER, StateGateBase

import gate_agents  # noqa: E402

HOOKS = os.path.join(os.path.dirname(SCRIPTS), "hooks")
POSIX_ONLY = unittest.skipIf(os.name == "nt", "the hook command is for a POSIX shell")
PLACEHOLDER = "PLUGIN_ROOT_ABSOLUTE_PATH"
REASON = "the gate says no"
# what each agent's documentation says a refusal looks like, written out here and not taken from the code under test
NESTED = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": REASON}
SHAPES = {
    "copilot": {"permissionDecision": "deny", "permissionDecisionReason": REASON},
    "cursor": {"permission": "deny", "user_message": REASON, "agent_message": REASON},
    "codex": {"hookSpecificOutput": NESTED},
    "droid": {"hookSpecificOutput": NESTED},
    "kimi": {"hookSpecificOutput": NESTED},
    "gemini": {"decision": "deny", "reason": REASON},
    "opencode": {"permissionDecision": "deny", "permissionDecisionReason": REASON},
}
ROOT_VARIABLES = {"copilot": "PLUGIN_ROOT", "cursor": "CURSOR_PLUGIN_ROOT", "codex": "PLUGIN_ROOT",
                  "droid": "DROID_PLUGIN_ROOT", "gemini": "extensionPath"}
SHELL_AGENTS = ("copilot", "cursor", "codex", "droid", "gemini", "kimi")


def load(name):
    """Return the parsed JSON hook file hooks/<name>."""
    with open(os.path.join(HOOKS, name), encoding="utf-8") as handle:
        return json.load(handle)


def hook_command(agent):
    """Return the shell command the agent's hook file runs before a tool call."""
    if agent == "copilot":
        return load("copilot-hooks.json")["hooks"]["preToolUse"][0]["bash"]
    if agent == "cursor":
        return load("cursor-hooks.json")["hooks"]["preToolUse"][0]["command"]
    if agent == "codex":
        return load("codex-hooks.json")["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    if agent == "droid":
        return load("droid-hooks.json")["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    if agent == "gemini":
        return load("gemini-hooks.json")["hooks"]["BeforeTool"][0]["hooks"][0]["command"]
    with open(os.path.join(HOOKS, "kimi-hooks.toml"), encoding="utf-8") as handle:
        return json.loads(re.search(r'^command = (".*")$', handle.read(), re.MULTILINE).group(1))


def shell_event(agent, command, cwd):
    """Return the pre-tool input the agent sends for a shell command."""
    ids = {"session_id": "s", "cwd": cwd}
    if agent == "copilot":  # the VS Code agent host's form, as measured in the sample
        return {"sessionId": "s", "cwd": cwd, "toolCalls": [{"id": "call_1", "name": "bash", "args": {"command": command}}]}
    if agent == "cursor":
        return {**ids, "hook_event_name": "preToolUse", "tool_name": "Shell", "tool_input": {"command": command}}
    if agent == "opencode":
        return {"tool": "bash", "args": {"command": command}, "cwd": cwd}
    name = {"codex": "Bash", "droid": "Execute", "gemini": "run_shell_command", "kimi": "Shell"}[agent]
    return {**ids, "tool_name": name, "tool_input": {"command": command}}


def write_event(agent, path, cwd):
    """Return the pre-tool input the agent sends for writing a file."""
    ids = {"session_id": "s", "cwd": cwd}
    if agent == "copilot":
        return {"sessionId": "s", "cwd": cwd, "toolCalls": [{"id": "call_1", "name": "create",
                                                              "args": {"path": path, "file_text": "x"}}]}
    if agent == "opencode":
        return {"tool": "write", "args": {"filePath": path, "content": "x"}, "cwd": cwd}
    if agent == "codex":
        patch = f"*** Begin Patch\n*** Update File: {path}\n@@\n-a\n+b\n*** End Patch"
        return {**ids, "tool_name": "apply_patch", "tool_input": {"command": patch}}
    name, key = {"cursor": ("Write", "file_path"), "droid": ("Create", "file_path"),
                 "gemini": ("write_file", "file_path"), "kimi": ("WriteFile", "path")}[agent]
    return {**ids, "tool_name": name, "tool_input": {key: path, "content": "x"}}


class HookFiles(unittest.TestCase):
    """What each hook file names and asks for."""

    def test_each_hook_file_parses_and_runs_only_the_gate(self):
        for agent in SHELL_AGENTS:
            command = hook_command(agent)
            with self.subTest(agent=agent):
                self.assertEqual(set(re.findall(r"[\w./${}-]*?(\w+\.py)", command)), {"loop_gate.py"})
                self.assertEqual(re.findall(r"\b(python3|py -3|python) ", command), ["python3", "py -3", "python"])
                self.assertEqual(command.count(f"hook --agent {agent}"), 3)
                self.assertTrue(command.endswith("exit 2; }"), "a failure of every interpreter must be a refusal")
                self.assertNotIn("$(", command)
                self.assertNotIn("`", command)

    def test_each_hook_file_names_the_event_the_documentation_names(self):
        self.assertEqual(list(load("copilot-hooks.json")["hooks"]), ["preToolUse"])
        self.assertEqual(load("copilot-hooks.json")["version"], 1)
        self.assertEqual(list(load("cursor-hooks.json")["hooks"]), ["preToolUse"])
        self.assertEqual(list(load("codex-hooks.json")["hooks"]), ["PreToolUse", "SubagentStop"])
        self.assertEqual(list(load("droid-hooks.json")["hooks"]), ["PreToolUse"])
        self.assertEqual(list(load("gemini-hooks.json")["hooks"]), ["BeforeTool"])
        with open(os.path.join(HOOKS, "kimi-hooks.toml"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('[[hooks]]\nevent = "PreToolUse"\n', text)

    def test_each_hook_file_asks_for_the_fail_closed_setting_its_agent_has(self):
        self.assertIs(load("cursor-hooks.json")["hooks"]["preToolUse"][0]["failClosed"], True)
        self.assertEqual(load("codex-hooks.json")["hooks"]["PreToolUse"][0]["hooks"][0]["onFailure"], "block")
        self.assertIn("exit 2", hook_command("droid"))
        self.assertIn("exit 2", hook_command("gemini"))

    def test_each_hook_file_matches_the_tools_the_agent_names(self):
        self.assertEqual(load("codex-hooks.json")["hooks"]["PreToolUse"][0]["matcher"], "Bash|apply_patch")
        self.assertEqual(load("codex-hooks.json")["hooks"]["SubagentStop"], [{"hooks": [{
            "type": "command", "timeout": 10,
            "command": 'python3 -E -s "${PLUGIN_ROOT}/scripts/run_log_hook.py" stop --agent codex; exit 0'}]}])
        for key, expect in (("droid-hooks.json", ("Execute", "Create", "Edit", "ApplyPatch")),
                            ("gemini-hooks.json", ("run_shell_command", "write_file", "replace"))):
            hooks = load(key)["hooks"]
            matcher = list(hooks.values())[0][0]["matcher"]
            for tool in expect:
                self.assertIn(tool, matcher.split("|"), (key, tool))

    def test_the_opencode_file_throws_a_refusal_and_never_uses_a_shell(self):
        with open(os.path.join(HOOKS, "opencode-gate.js"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('"tool.execute.before"', text)
        self.assertIn("throw new Error(reason)", text)
        self.assertIn("spawnSync(exe, [", text)
        self.assertNotIn("shell:", text)
        self.assertNotRegex(text, r"\bexec(Sync)?\(")
        self.assertEqual(re.findall(r"loop_gate\.py", text), ["loop_gate.py"])
        self.assertEqual(re.findall(r"^export ", text, re.MULTILINE), ["export "], "OpenCode V1 runs every export")

    def test_the_claude_hook_file_is_untouched(self):
        with open(os.path.join(HOOKS, "claude-hooks.json"), encoding="utf-8") as handle:
            self.assertNotIn("--agent", handle.read())


class Shapes(unittest.TestCase):
    """The refusal each agent reads."""

    def test_each_agents_refusal_is_the_shape_its_documentation_names(self):
        for agent, shape in SHAPES.items():
            with self.subTest(agent=agent):
                self.assertEqual(json.loads(gate_agents.refusal(agent, REASON)), shape)

    def test_codex_gets_no_top_level_key_its_schema_does_not_list(self):
        allowed = {"continue", "decision", "hookSpecificOutput", "reason", "stopReason", "suppressOutput", "systemMessage"}
        self.assertLessEqual(set(json.loads(gate_agents.refusal("codex", REASON))), allowed)

    def test_every_agent_is_known_and_the_default_is_claude_code(self):
        self.assertEqual(set(gate_agents.AGENTS), set(SHAPES) | {"claude"})
        self.assertFalse(gate_agents.named(None))
        self.assertFalse(gate_agents.named("claude"))

    def test_the_calls_of_each_input_shape_are_read_as_claude_codes(self):
        cwd = "/r"
        for agent in SHAPES:
            with self.subTest(agent=agent):
                (call,) = gate_agents.calls(agent, shell_event(agent, "ls", cwd))
                self.assertEqual((call["tool_name"], call["tool_input"]["command"], call["cwd"]), ("Bash", "ls", cwd))
                (call,) = gate_agents.calls(agent, write_event(agent, "/r/a.txt", cwd))
                self.assertIn(call["tool_name"], ("Write", "Edit"))
        cli = {"sessionId": "s", "timestamp": 1, "cwd": cwd, "toolName": "powershell", "toolArgs": {"command": "ls"}}
        self.assertEqual(gate_agents.calls("copilot", cli)[0]["tool_name"], "PowerShell")
        pascal = {"hook_event_name": "PreToolUse", "session_id": "s", "cwd": cwd, "tool_name": "Bash",
                  "tool_input": {"command": "ls"}}
        self.assertEqual([call["tool_name"] for call in gate_agents.calls("copilot", pascal)], ["Bash"])
        self.assertEqual(gate_agents.patch_paths("*** Begin Patch\n*** Add File: a\n*** Update File: b\n"
                                                 "*** Move to: c\n*** Delete File: d\n*** End Patch"), ["a", "b", "c", "d"])

    def test_input_it_cannot_read_is_an_error_for_the_hook_to_refuse(self):
        for agent in SHAPES:
            for bad in (None, [], "x", {}, {"tool_name": 3, "tool_input": {}}, {"tool_name": "x", "tool_input": 3}):
                with self.subTest(agent=agent, bad=bad), self.assertRaises((TypeError, KeyError, ValueError)):
                    gate_agents.calls(agent, bad)
        with self.assertRaises(TypeError):
            gate_agents.calls("copilot", {"toolCalls": []})


class Refused(StateGateBase):
    """The loop's own state files, refused through each agent's hook input and answered in its shape."""

    def run_gate(self, agent, event, env=None):
        """Run loop_gate.py hook --agent as the agent's hook command would and return (exit code, stdout, stderr)."""
        done = subprocess.run(["python3" if shutil.which("python3") else "python", os.path.join(SCRIPTS, "loop_gate.py"),
                               "hook", "--agent", agent], input=event if isinstance(event, str) else json.dumps(event),
                              capture_output=True, text=True, env={**os.environ, **self.env, **(env or {})}, check=False)
        return done.returncode, done.stdout, done.stderr

    def assert_refused(self, agent, event):
        """Assert one refusal in the agent's shape, naming the loop's own state, and return its reason."""
        code, out, err = self.run_gate(agent, event)
        self.assertEqual(code, 0, err)
        answer = json.loads(out)  # exactly one JSON object: a second one would make the whole output unreadable
        reason = json.loads(gate_agents.refusal(agent, "x"))
        self.assertEqual(set(answer), set(reason), (agent, out))
        text = json.dumps(answer)
        self.assertIn(MARKER, text)
        return text

    def test_a_shell_write_to_the_loops_state_is_refused_in_each_agents_shape(self):
        target = self.targets()[0]
        for agent in SHAPES:
            with self.subTest(agent=agent):
                self.assert_refused(agent, shell_event(agent, f"echo x > {target}", self.repo))

    def test_a_file_write_to_the_loops_state_is_refused_in_each_agents_shape(self):
        for agent in SHAPES:
            for target in self.targets()[:3]:
                with self.subTest(agent=agent, target=target):
                    self.assert_refused(agent, write_event(agent, target, self.repo))

    def test_an_ordinary_call_is_silent_in_each_agents_shape(self):
        for agent in SHAPES:
            for event in (shell_event(agent, "ls", self.repo), write_event(agent, os.path.join(self.repo, "a.txt"), self.repo)):
                with self.subTest(agent=agent, event=event):
                    self.assertEqual(self.run_gate(agent, event)[:2], (0, ""))

    def test_unreadable_input_is_refused_in_each_agents_shape(self):
        for agent in SHAPES:
            for event in ("", "not json", "[]", "{}", json.dumps({"tool_name": "Bash"})):
                with self.subTest(agent=agent, event=event):
                    code, out, err = self.run_gate(agent, event)
                    self.assertEqual(code, 0, err)
                    self.assertEqual(set(json.loads(out)), set(json.loads(gate_agents.refusal(agent, "x"))))

    def test_a_batch_of_copilot_calls_gets_one_answer_for_the_first_refusal(self):
        batch = {"sessionId": "s", "cwd": self.repo, "toolCalls": [
            {"id": "1", "name": "bash", "args": {"command": "ls"}},
            {"id": "2", "name": "bash", "args": {"command": f"echo x > {self.targets()[0]}"}},
            {"id": "3", "name": "bash", "args": {"command": f"echo y > {self.targets()[1]}"}}]}
        self.assert_refused("copilot", batch)

    def test_a_codex_patch_that_names_state_among_other_files_is_refused(self):
        patch = f"*** Begin Patch\n*** Add File: {self.repo}/new.txt\n+x\n*** Update File: {self.targets()[0]}\n@@\n-a\n+b\n"
        event = {"session_id": "s", "cwd": self.repo, "tool_name": "apply_patch", "tool_input": {"command": patch}}
        self.assert_refused("codex", event)

    def test_the_claude_code_answer_is_the_same_bytes_as_before(self):
        target = self.targets()[0]
        event = {"session_id": "s", "cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": "Write",
                 "tool_input": {"file_path": target, "content": "x"}}
        done = subprocess.run(["python3" if shutil.which("python3") else "python", os.path.join(SCRIPTS, "loop_gate.py"),
                               "hook"], input=json.dumps(event), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env})
        answer = json.loads(done.stdout)
        reason = answer["permissionDecisionReason"]
        decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
        expected = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision})
        self.assertEqual(done.stdout, expected + "\n")

    def test_an_unknown_agent_name_is_not_accepted(self):
        done = subprocess.run(["python3", os.path.join(SCRIPTS, "loop_gate.py"), "hook", "--agent", "nope"],
                              input="{}", capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 2)


@POSIX_ONLY
class HookCommands(StateGateBase):
    """The command each hook file runs, in a POSIX shell, as the agent runs it."""

    def run_command(self, agent, event, path=None, root=True):
        """Run the agent's hook command in sh with the plugin root set; return (exit code, stdout, stderr)."""
        command = hook_command(agent).replace(PLACEHOLDER, os.path.dirname(SCRIPTS))
        env = {**os.environ, **self.env, "PATH": path if path is not None else os.environ["PATH"]}
        if root and agent in ROOT_VARIABLES:
            env[ROOT_VARIABLES[agent]] = os.path.dirname(SCRIPTS)
        done = subprocess.run([SH, "-c", command], input=json.dumps(event), capture_output=True, text=True, env=env,
                              check=False)
        return done.returncode, done.stdout, done.stderr

    def test_each_hook_command_refuses_a_state_write_in_its_agents_shape(self):
        for agent in SHELL_AGENTS:
            with self.subTest(agent=agent):
                code, out, err = self.run_command(agent, write_event(agent, self.targets()[0], self.repo))
                self.assertEqual(code, 0, err)
                self.assertEqual(set(json.loads(out)), set(json.loads(gate_agents.refusal(agent, "x"))))
                self.assertIn(MARKER, out)

    def test_each_hook_command_is_silent_for_an_ordinary_call(self):
        for agent in SHELL_AGENTS:
            with self.subTest(agent=agent):
                self.assertEqual(self.run_command(agent, shell_event(agent, "ls", self.repo))[:2], (0, ""))

    def test_each_hook_command_fails_closed_with_no_python_or_no_plugin_root(self):
        with tempfile.TemporaryDirectory() as empty:
            for agent in SHELL_AGENTS:
                with self.subTest(agent=agent, case="no python"):
                    code, out, err = self.run_command(agent, shell_event(agent, "ls", self.repo), path=empty)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn("refused", err)
        for agent in ROOT_VARIABLES:
            with self.subTest(agent=agent, case="no plugin root"):
                code, out, err = self.run_command(agent, shell_event(agent, "ls", self.repo), root=False)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("refused", err)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class OpenCodePlugin(StateGateBase):
    """The OpenCode plugin file, run by node the way OpenCode calls a V1 plugin."""

    def call(self, tool, args):
        """Call the plugin's tool.execute.before; return the thrown message, or "" when it let the call through."""
        script = ("import(process.argv[1]).then(async (m) => { const p = await m.EngineeringLoopGate({directory: "
                  "process.argv[2]}); try { await p['tool.execute.before']({tool: process.argv[3]}, "
                  "{args: JSON.parse(process.argv[4])}); } catch (e) { process.stdout.write('THROWN:' + e.message); } })")
        done = subprocess.run(["node", "-e", script, file_url(os.path.join(HOOKS, "opencode-gate.js")), self.repo, tool,
                               json.dumps(args)], capture_output=True, text=True, env={**os.environ, **self.env}, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_a_refused_call_is_thrown_and_an_ordinary_one_passes(self):
        self.assertIn(MARKER, self.call("bash", {"command": f"echo x > {self.targets()[0]}"}))
        self.assertTrue(self.call("write", {"filePath": self.targets()[1], "content": "x"}).startswith("THROWN:"))
        self.assertEqual(self.call("bash", {"command": "ls"}), "")

    def test_a_call_the_gate_cannot_read_is_thrown(self):
        self.assertIn("refused", self.call("bash", {}))


if __name__ == "__main__":
    unittest.main()
