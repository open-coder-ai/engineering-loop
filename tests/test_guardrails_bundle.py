"""Tests that the vendored Chock bundle matches its recorded pin, resolves every pack and is data only."""
import copy
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
FOLDER = os.path.join(PLUGIN, "guardrails")
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)


def load(*parts):
    """Return the parsed JSON file at the path."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


def pack_references(text, ids):
    """Return the pack ids a text names as a pack: after a `Guardrails:` label, or quoted on a guardrail line."""
    found = set()
    for line in text.splitlines():
        for item in ids:
            word = r"(?<![\w-])" + re.escape(item) + r"(?![\w-])"
            label = re.search(r"Guardrails:[^\n]*" + word, line)
            quote = r"[\"'`]" + re.escape(item) + r"[\"'`]"
            quoted = re.search(r"guardrail", line, re.IGNORECASE) and re.search(quote, line)
            if label or quoted:
                found.add(item)
    return found


class Bundle(unittest.TestCase):
    """The bundle folder against tools/guardrails.json and its lock."""

    def setUp(self):
        self.definition = load(ROOT, "tools", "guardrails.json")
        self.lock = load(FOLDER, "guardrails.lock.json")
        self.index = load(FOLDER, "packs.json")

    def test_the_bundle_matches_its_recorded_pin_and_hashes(self):
        self.assertEqual(packaging.guardrails_problems(), [])
        self.assertEqual(packaging.tree_hashes(os.path.join(FOLDER, "bundle")), self.lock["files"])
        self.assertEqual(self.lock["catalog"], self.definition["catalog"])
        self.assertRegex(self.lock["catalog"]["ref"], r"^[0-9a-f]{40}$")

    def test_every_policy_of_every_pack_is_in_the_bundle(self):
        self.assertTrue(self.index["packs"])
        for pack in self.index["packs"]:
            self.assertTrue(pack["policies"], pack["id"])
            for item in pack["policies"]:
                self.assertIn(item, self.lock["policies"], item)
                self.assertTrue(os.path.isdir(os.path.join(FOLDER, "bundle", "scripts", item)), item)
        defined = {pack["id"]: pack["policies"] for pack in self.definition["packs"]}
        self.assertEqual({pack["id"]: pack["policies"] for pack in self.index["packs"]}, defined)
        self.assertEqual(self.lock["left_out"], [])

    def test_the_licence_ships_beside_the_vendored_code(self):
        with open(os.path.join(FOLDER, "bundle", "LICENSE"), encoding="utf-8") as handle:
            self.assertIn("Apache License", handle.read())

    def test_a_changed_extra_or_missing_bundle_file_fails_the_check(self):
        for change in ("edit", "add", "remove"):
            with tempfile.TemporaryDirectory() as tmp:
                folder = os.path.join(tmp, "guardrails")
                shutil.copytree(FOLDER, folder)
                self.assertEqual(packaging.guardrails_problems(folder=folder), [])
                target = os.path.join(folder, "bundle", "scripts", "launch.sh")
                if change == "edit":
                    with open(target, "a", encoding="utf-8") as handle:
                        handle.write("# tampered\n")
                elif change == "add":
                    with open(os.path.join(folder, "bundle", "extra.py"), "w", encoding="utf-8") as handle:
                        handle.write("x = 1\n")
                else:
                    os.remove(target)
                self.assertTrue(packaging.guardrails_problems(folder=folder), change)

    def test_a_changed_pin_or_index_fails_the_check(self):
        moved = copy.deepcopy(self.definition)
        moved["catalog"]["ref"] = "0" * 40
        self.assertTrue(packaging.guardrails_problems(moved))
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "guardrails")
            shutil.copytree(FOLDER, folder)
            with open(os.path.join(folder, "packs.json"), "a", encoding="utf-8") as handle:
                handle.write(" ")
            self.assertTrue(packaging.guardrails_problems(folder=folder))

    def test_a_pack_added_to_the_data_needs_no_code_change(self):
        more = copy.deepcopy(self.definition)
        some = self.index["packs"][0]["policies"][:2]
        more["packs"].append({"id": "extra-pack", "title": "Extra", "purpose": "Another pack.",
                              "propose_when": "The brief names it.", "policies": some + ["not-bundled"]})
        index = packaging.pack_index(more, self.lock["policies"])
        self.assertEqual(index["packs"][-1]["policies"], some)
        self.assertEqual(index["packs"][:-1], self.index["packs"])
        self.assertEqual(packaging.pack_ids(more), packaging.pack_ids(self.definition) + ["not-bundled"])
        self.assertIn("packs.json is not what tools/guardrails.json generates", packaging.guardrails_problems(more))
        with self.assertRaises(ValueError):
            packaging.pack_index({**more, "packs": more["packs"] + [more["packs"][-1]]}, self.lock["policies"])

    def test_regenerating_without_chock_says_so(self):
        with mock.patch.dict(sys.modules, {"chock": None, "chock.scaffold": None, "chock.scaffold.add": None}):
            message = packaging.build_bundle(self.definition, tempfile.gettempdir())
        self.assertIn("cannot rebuild the guardrails bundle", message)
        self.assertIn("chock", message)


class DataOnly(unittest.TestCase):
    """The bundle is never registered as hooks, and no loop file names a pack."""

    def test_the_plugin_registers_only_its_own_hooks_file(self):
        manifest = load(PLUGIN, ".claude-plugin", "plugin.json")
        self.assertEqual(manifest["hooks"], "./hooks/claude-hooks.json")
        self.assertEqual(os.listdir(os.path.join(PLUGIN, "hooks")), ["claude-hooks.json"])
        registered = load(PLUGIN, "hooks", "claude-hooks.json")
        commands = [hook["command"] for group in registered["hooks"]["PreToolUse"] for hook in group["hooks"]]
        self.assertEqual(len(commands), 1)
        self.assertIn("scripts/loop_gate.py", commands[0])
        self.assertNotIn("guardrails", json.dumps(registered))
        for name in (".claude-plugin/plugin.json", ".cursor-plugin/plugin.json", ".codex-plugin/plugin.json",
                     ".devin-plugin/plugin.json", ".factory-plugin/plugin.json", "kimi.plugin.json"):
            self.assertNotIn("guardrails", json.dumps(load(PLUGIN, name).get("hooks", "")), name)

    def test_the_bundle_sits_where_claude_code_does_not_look_for_hooks_skills_or_agents(self):
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "hooks", "hooks.json")))
        for here, _, names in os.walk(PLUGIN):
            if "hooks.json" in names:
                self.assertTrue(os.path.relpath(here, PLUGIN).startswith(os.path.join("guardrails", "bundle")), here)
        manifest = load(PLUGIN, ".claude-plugin", "plugin.json")
        for key in ("skills", "commands", "mcpServers"):
            self.assertNotIn(key, manifest)
        self.assertTrue(all(path.startswith("./skills/") for path in manifest["agents"]))

    def test_the_checker_flags_a_pack_reference_and_not_plain_words(self):
        ids = ["alpha", "ci"]
        self.assertEqual(pack_references("- Guardrails: alpha, beta", ids), {"alpha"})
        self.assertEqual(pack_references('guardrail packs are "ci" or x', ids), {"ci"})
        self.assertEqual(pack_references("change settings, CI or guardrails", ids), set())
        self.assertEqual(pack_references("Guardrails: [repo | agent | none]", ids), set())

    def test_no_script_or_skill_text_names_a_pack_id(self):
        ids = [pack["id"] for pack in load(FOLDER, "packs.json")["packs"]]
        self.assertTrue(ids)
        named = []
        for top in ("scripts", "skills"):
            for here, _, names in os.walk(os.path.join(PLUGIN, top)):
                for name in names:
                    path = os.path.join(here, name)
                    with open(path, encoding="utf-8", errors="replace") as handle:
                        found = pack_references(handle.read(), ids)
                    named += [f"{os.path.relpath(path, PLUGIN)}: {item}" for item in sorted(found)]
        self.assertEqual(named, [])


if __name__ == "__main__":
    unittest.main()
