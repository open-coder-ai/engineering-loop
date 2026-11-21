"""Tests that every agent's manifest parses, agrees with the others and points at files that exist."""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
PLUGIN_MANIFESTS = (
    ".claude-plugin/plugin.json",
    ".cursor-plugin/plugin.json",
    ".codex-plugin/plugin.json",
    ".devin-plugin/plugin.json",
    "plugin.json",
)
MARKETPLACES = (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json")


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

    def test_copilot_has_a_copy_of_every_agent_without_claude_only_fields(self):
        for path in load(PLUGIN, ".claude-plugin/plugin.json")["agents"]:
            name = os.path.basename(path)[: -len(".md")]
            with open(os.path.join(PLUGIN, "com.github.copilot", "agents", f"{name}.agent.md"), encoding="utf-8") as handle:
                frontmatter = handle.read().split("---\n")[1]
            self.assertIn(f"name: {name}\n", frontmatter)
            self.assertNotIn("tools:", frontmatter)
            self.assertNotIn("model:", frontmatter)

    def test_every_plugin_manifest_has_the_same_name_version_and_description(self):
        first = load(PLUGIN, PLUGIN_MANIFESTS[0])
        for name in PLUGIN_MANIFESTS:
            manifest = load(PLUGIN, name)
            for key in ("name", "version", "description", "license"):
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

    def test_every_marketplace_points_at_the_plugin(self):
        for name in MARKETPLACES:
            plugins = load(ROOT, name)["plugins"]
            self.assertEqual([plugin["name"] for plugin in plugins], ["engineering-loop"], name)
            self.assertTrue(os.path.samefile(os.path.join(ROOT, plugins[0]["source"]), PLUGIN), name)


if __name__ == "__main__":
    unittest.main()
