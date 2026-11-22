"""Tests that the README figure names exactly what the plugin ships, and that both READMEs show it."""
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
ASSETS = os.path.join(ROOT, "docs", "assets")


def load(*parts):
    """Return the parsed JSON file at the path."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


class Figure(unittest.TestCase):
    """docs/assets/engineering-loop.json against the plugin."""

    def setUp(self):
        """Read the figure's text."""
        self.figure = load(ASSETS, "engineering-loop.json")
        self.stages = self.figure["stages"]

    def test_stages_are_the_five_stage_skills_in_order(self):
        self.assertEqual([stage["id"] for stage in self.stages], ["spec", "plan", "build", "verify", "ship"])
        for stage in self.stages:
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", stage["id"], "SKILL.md")), stage["id"])

    def test_the_outer_loop_is_the_run_skill_and_every_stage_names_its_inner_loop(self):
        self.assertEqual(self.figure["outer"]["skill"], "/engineering-loop:run")
        self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", "run", "SKILL.md")))
        self.assertEqual(self.figure["inner"]["skill"], "/engineering-loop:")
        for stage in self.stages:
            self.assertTrue(stage["loop"], stage["id"])

    def test_agents_are_exactly_the_agents_the_plugin_lists(self):
        drawn = {agent["file"] for stage in self.stages for group in stage["groups"] for agent in group["agents"]}
        listed = {path[2:] for path in load(PLUGIN, ".claude-plugin", "plugin.json")["agents"]}
        self.assertEqual(drawn, listed)

    def test_each_agent_is_labelled_with_its_own_name(self):
        for stage in self.stages:
            for group in stage["groups"]:
                for agent in group["agents"]:
                    name = os.path.basename(agent["file"])[: -len(".md")].replace("-", " ")
                    self.assertEqual(agent["label"], name)

    def test_checks_are_exactly_the_scripts_the_plugin_ships(self):
        drawn = {check["script"] for stage in self.stages for check in stage["checks"]}
        shipped = {name for name in os.listdir(os.path.join(PLUGIN, "scripts"))
                   if name.endswith(".py") and name not in ("loop_md.py", "loop_paths.py", "dry_run.py")}
        self.assertEqual(drawn, shipped)

    def test_only_the_gate_script_is_drawn_as_a_gate(self):
        for stage in self.stages:
            for check in stage["checks"]:
                self.assertEqual(bool(check.get("gate")), check["script"] == "loop_gate.py", check["label"])

    def test_the_four_rules_are_named(self):
        self.assertEqual(len(self.figure["rules"]), 4)

    def test_both_readmes_show_the_image(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "engineering-loop.png")))
        for readme, link in ((os.path.join(ROOT, "README.md"), "docs/assets/engineering-loop.png"),
                             (os.path.join(PLUGIN, "README.md"), "../../docs/assets/engineering-loop.png")):
            with open(readme, encoding="utf-8") as handle:
                self.assertIn(f'src="{link}"', handle.read())
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(readme), link)))


if __name__ == "__main__":
    unittest.main()
