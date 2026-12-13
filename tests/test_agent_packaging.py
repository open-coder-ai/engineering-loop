"""EL-X2: each agent's hook file ships in that agent's package, under the name the agent reads."""
import importlib.util
import json
import os
import tempfile
import unittest

import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class Manifests(unittest.TestCase):
    """The generated manifests name a hook file that exists."""

    def test_codex_cursor_and_droid_manifests_point_at_their_hook_file(self):
        for folder, agent in ((".codex-plugin", "codex"), (".cursor-plugin", "cursor"), (".factory-plugin", "droid")):
            with self.subTest(agent=agent):
                path = json.loads(read(os.path.join(PLUGIN, folder, "plugin.json")))["hooks"]
                self.assertEqual(path, f"./hooks/{agent}-hooks.json")
                self.assertTrue(os.path.isfile(os.path.join(PLUGIN, path)))

    def test_every_hook_the_vendors_file_names_exists(self):
        vendors = json.loads(read(os.path.join(ROOT, "tools", "vendors.json")))
        for name, vendor in vendors.items():
            for source in vendor.get("files", {}).values():
                with self.subTest(agent=name):
                    self.assertTrue(os.path.isfile(os.path.join(PLUGIN, *source.split("/"))), source)


class Builds(unittest.TestCase):
    """The folder a build-only agent installs from holds its hook file under the name it reads."""

    def build(self, name):
        """Build an agent's folder in a new temporary folder; return (exit code, folder)."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        out = os.path.join(holder.name, name)
        return packaging.build(name, out), out

    def test_gemini_gets_hooks_json_beside_its_extension_manifest(self):
        code, out = self.build("gemini")
        self.assertEqual(code, 0)
        self.assertEqual(read(os.path.join(out, "hooks", "hooks.json")), read(os.path.join(PLUGIN, "hooks", "gemini-hooks.json")))
        self.assertEqual(set(json.loads(read(os.path.join(out, "gemini-extension.json")))), {"name", "version", "description"})
        self.assertEqual(os.listdir(os.path.join(out, "hooks")), ["hooks.json"])

    def test_copilot_gets_hooks_json_and_opencode_its_plugin_file(self):
        code, out = self.build("copilot")
        self.assertEqual(code, 0)
        self.assertEqual(read(os.path.join(out, "hooks", "hooks.json")), read(os.path.join(PLUGIN, "hooks", "copilot-hooks.json")))
        code, out = self.build("opencode")
        self.assertEqual(code, 0)
        self.assertEqual(read(os.path.join(out, "hooks", "opencode-gate.js")), read(os.path.join(PLUGIN, "hooks", "opencode-gate.js")))
        self.assertTrue(os.path.isfile(os.path.join(out, "scripts", "loop_gate.py")), "the plugin finds the gate at ../scripts")

    def test_a_second_build_into_the_same_folder_is_accepted_and_goose_has_no_hook(self):
        code, out = self.build("gemini")
        self.assertEqual((code, packaging.build("gemini", out)), (0, 0))
        code, out = self.build("goose")
        self.assertEqual((code, os.path.exists(os.path.join(out, "hooks"))), (0, False))


if __name__ == "__main__":
    unittest.main()
