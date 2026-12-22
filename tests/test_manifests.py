"""Tests that every agent's manifest parses, agrees with the others and points at files that exist."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
PLUGIN_MANIFESTS = (
    ".claude-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".devin-plugin/plugin.json",
    ".factory-plugin/plugin.json",
    "kimi.plugin.json",
)
MARKETPLACES = (
    ".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json", ".factory-plugin/marketplace.json",
)


def load(*parts):
    """Return the parsed JSON file at the path."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


class Manifests(unittest.TestCase):
    """The manifests of the plugin and its marketplaces."""

    def test_generated_files_are_current(self):
        script = os.path.join(ROOT, "tools", "build_packaging.py")
        result = subprocess.run([sys.executable, script, "--check"], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_every_plugin_manifest_has_the_same_name_version_and_description(self):
        first = load(PLUGIN, PLUGIN_MANIFESTS[0])
        for name in PLUGIN_MANIFESTS:
            manifest = load(PLUGIN, name)
            for key in ("name", "version", "description"):
                self.assertEqual(manifest[key], first[key], f"{name}: {key}")

    def test_every_listed_agent_file_exists_and_every_agent_file_is_listed(self):
        on_disk = set()
        for folder, _, files in os.walk(os.path.join(PLUGIN, "skills")):
            if os.path.basename(folder) == "agents":
                on_disk.update(os.path.relpath(os.path.join(folder, name), PLUGIN).replace(os.sep, "/") for name in files)
        for name in (".claude-plugin/plugin.json", ".cursor-plugin/plugin.json"):
            listed = {path[2:] if path.startswith("./") else path for path in load(PLUGIN, name)["agents"]}
            self.assertEqual(listed, on_disk, name)

    def test_skills_folder_named_by_a_manifest_exists(self):
        for name in PLUGIN_MANIFESTS:
            skills = load(PLUGIN, name).get("skills")
            if skills is not None:
                self.assertTrue(os.path.isdir(os.path.join(PLUGIN, skills)), name)

    def test_the_claude_hooks_file_exists_and_runs_the_gate(self):
        hooks = load(PLUGIN, load(PLUGIN, ".claude-plugin/plugin.json")["hooks"])
        gate = [hook["command"] for entry in hooks["hooks"]["PreToolUse"] if entry["matcher"] not in ("Agent", "SubagentHandback")
                for hook in entry["hooks"]]
        self.assertEqual(len(gate), 1)
        self.assertIn("scripts/loop_gate.py", gate[0])
        agent = [hook["command"] for event in ("PreToolUse", "PostToolUse") for entry in hooks["hooks"][event]
                 if entry["matcher"] == "Agent" for hook in entry["hooks"]]
        self.assertEqual(len(agent), 2)
        self.assertTrue(all("scripts/run_log_hook.py" in command for command in agent))
        handback = [hook["command"] for entry in hooks["hooks"]["PreToolUse"] if entry["matcher"] == "SubagentHandback"
                    for hook in entry["hooks"]]
        self.assertEqual(len(handback), 1)
        self.assertIn('scripts/run_log_hook.py\" handback', handback[0])
        self.assertTrue(os.path.exists(os.path.join(PLUGIN, "scripts", "loop_gate.py")))

    def build(self, *args):
        """Run the packaging tool and return (exit code, output)."""
        script = os.path.join(ROOT, "tools", "build_packaging.py")
        result = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, check=False)
        return result.returncode, result.stdout + result.stderr

    def test_antigravity_build_is_its_own_manifest_with_the_shared_skills_and_scripts(self):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "engineering-loop")
            code, text = self.build("--build", "antigravity", "--out", out)
            self.assertEqual(code, 0, text)
            manifest = load(out, "plugin.json")
            self.assertEqual(sorted(manifest), ["description", "name"])
            self.assertRegex(manifest["name"], re.compile(r"^[a-zA-Z0-9-_]+$"))
            for path in ("skills/run/SKILL.md", "skills/build/agents/reviewer-agent.md", "scripts/loop_gate.py"):
                self.assertTrue(os.path.exists(os.path.join(out, path)), path)
            self.assertFalse(os.path.exists(os.path.join(out, "hooks")))
            self.assertEqual(self.build("--build", "antigravity", "--out", out)[0], 0)

    def test_goose_build_has_no_manifest_and_can_be_rebuilt(self):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "engineering-loop")
            self.assertEqual(self.build("--build", "goose", "--out", out)[0], 0)
            self.assertEqual(sorted(os.listdir(out)), ["guardrails", "scripts", "skills"])
            self.assertEqual(self.build("--build", "goose", "--out", out)[0], 0)

    def test_no_root_plugin_json_is_committed_for_copilot_to_pick_up(self):
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "plugin.json")))
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, ".plugin")))

    def test_build_refuses_a_folder_that_holds_something_else(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as handle:
                handle.write("mine\n")
            code, text = self.build("--build", "antigravity", "--out", folder)
            self.assertEqual(code, 2)
            self.assertIn("not empty", text)
            self.assertEqual(os.listdir(folder), ["notes.txt"])

    def test_check_with_build_is_refused_before_any_file_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "engineering-loop")
            for args in (("--check", "--build", "goose", "--out", out), ("--build", "goose", "--out", out, "--check")):
                code, text = self.build(*args)
                self.assertEqual(code, 2, text)
                self.assertIn("not allowed with argument", text)
                self.assertEqual(os.listdir(folder), [], args)

    def test_build_refuses_an_agent_that_reads_the_repo_directly(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.build("--build", "cursor", "--out", os.path.join(folder, "x"))[0], 2)

    def test_every_marketplace_points_at_the_plugin(self):
        for name in MARKETPLACES:
            plugins = load(ROOT, name)["plugins"]
            self.assertEqual([plugin["name"] for plugin in plugins], ["engineering-loop"], name)
            self.assertTrue(os.path.samefile(os.path.join(ROOT, plugins[0]["source"]), PLUGIN), name)


if __name__ == "__main__":
    unittest.main()
