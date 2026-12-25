"""HOOK-FIX: each shipped hook file says truthfully what happens when the hook fails, and the Claude Code gate hook blocks
on a timeout or a crash (docs: code.claude.com/docs/en/hooks, "Block the action when a hook fails", onFailure)."""
import json
import os
import unittest

from helpers import SCRIPTS

HOOKS = os.path.join(os.path.dirname(SCRIPTS), "hooks")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HOOKS)))


def load(name):
    with open(os.path.join(HOOKS, name), encoding="utf-8") as handle:
        return json.load(handle)


def text(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class ClaudeHookFailure(unittest.TestCase):
    def test_the_gate_hook_blocks_when_it_fails_or_times_out(self):
        gate = load("claude-hooks.json")["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertIn("loop_gate.py", gate["command"])
        self.assertEqual(gate.get("onFailure"), "block")

    def test_the_run_log_hooks_stay_non_blocking(self):
        # a record writer must never stop a tool call: a correct change leaves these without onFailure "block"
        hooks = load("claude-hooks.json")["hooks"]
        logs = [h for event in hooks.values() for entry in event if entry.get("matcher") == "Agent"
                for h in entry["hooks"]]
        self.assertEqual(len(logs), 2)
        for hook in logs:
            self.assertIn("run_log_hook.py", hook["command"])
            self.assertNotEqual(hook.get("onFailure"), "block")

    def test_the_rules_hooks_stay_non_blocking(self):
        # it answers nothing on any doubt and the gate is what refuses: a failure of it must stop no call
        hooks = load("claude-hooks.json")["hooks"]
        asked = [(name, h) for name, event in hooks.items() for entry in event for h in entry["hooks"]
                 if "project_rules_hook.py" in h["command"]]
        self.assertEqual([name for name, _ in asked], ["PreToolUse", "PostToolUse", "Stop"])
        for _, hook in asked:
            self.assertNotIn("onFailure", hook)
            self.assertEqual(hook["timeout"], 5)


class RecordedFailureModes(unittest.TestCase):
    def rows(self):
        rows = {}
        for line in text(os.path.join(HOOKS, "AGENTS-HOOKS.md")).splitlines():
            if line.startswith("| ") and not line.startswith("| Agent") and not line.startswith("|---"):
                cells = [c.strip() for c in line.strip("|").split("|")]
                rows[cells[0]] = cells
        return rows

    def test_codex_is_not_called_fail_closed(self):
        row = self.rows()["Codex"]
        self.assertIn("fail-open", row[4])
        self.assertIn("unverified", row[4])
        self.assertNotIn("yes", row[4].lower().split(":")[0])

    def test_codex_says_what_its_source_does_with_a_failed_and_with_an_untrusted_hook(self):
        with open(os.path.join(ROOT, "tools", "vendors.json"), encoding="utf-8") as handle:
            basis = json.load(handle)["codex"]["basis"]
        for said in (self.rows()["Codex"][4], basis):
            self.assertRegex(said, r"a crash, a timeout and exit 2 refuse")
            self.assertRegex(said, r"skipped, which is fail-open")
        self.assertNotIn("fail-open per the vendor docs", text(os.path.join(HOOKS, "AGENTS-HOOKS.md")))

    def test_opencode_records_that_the_v1_file_may_not_load(self):
        row = self.rows()["OpenCode"]
        self.assertIn("V1", row[3] + row[4] + row[6])
        self.assertIn("V2", text(os.path.join(HOOKS, "opencode-gate.js")))

    def test_devin_is_recorded_as_having_blocking_hooks(self):
        vendors = json.loads(text(os.path.join(ROOT, "tools", "vendors.json")))
        basis = vendors["devin"]["basis"]
        self.assertIn("PreToolUse", basis)
        self.assertIn("exit 2", basis)
        self.assertIn("unverified against docs", basis)
        self.assertIn("Devin", text(os.path.join(HOOKS, "AGENTS-HOOKS.md")))

    def test_codex_basis_says_fail_open(self):
        vendors = json.loads(text(os.path.join(ROOT, "tools", "vendors.json")))
        self.assertIn("fail-open", vendors["codex"]["basis"])


if __name__ == "__main__":
    unittest.main()
