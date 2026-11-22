"""Tests that the check packs, their areas and the agents that apply them agree."""
import glob
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
PACKS = os.path.join(PLUGIN, "skills", "rules", "checks")
SECTIONS = ["Plan", "Tests", "Code", "Review", "Verify"]
PERSONAS = ("you are a senior", "senior backend", "senior frontend", "years of experience", "world-class", "expert in")
APPLY_PACKS = (
    "planner", "plan-challenger", "test-author", "builder", "implementer", "reviewer", "verifier", "security-reviewer",
)
SIZING_FLAGS = {"public_interface", "data_or_migration", "config_or_ci"}


def read(path):
    """Return the text of a file."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def agent_files():
    """Return {agent name without '-agent': path} for every agent file in the plugin."""
    paths = glob.glob(os.path.join(PLUGIN, "skills", "*", "agents", "*-agent.md"))
    return {os.path.basename(path)[: -len("-agent.md")]: path for path in paths}


class CheckPacks(unittest.TestCase):
    """The packs under skills/rules/checks against check_areas.json and the agent files."""

    def setUp(self):
        """Read the areas file and list the packs."""
        with open(os.path.join(PLUGIN, "scripts", "check_areas.json"), encoding="utf-8") as handle:
            self.areas = json.load(handle)
        self.packs = {name[: -len(".md")]: os.path.join(PACKS, name) for name in os.listdir(PACKS) if name.endswith(".md")}

    def test_every_area_has_a_pack_and_every_pack_an_area(self):
        self.assertEqual(set(self.areas), set(self.packs))

    def test_every_pack_has_the_five_sections_in_order_each_with_a_bullet(self):
        for name, path in self.packs.items():
            parts = re.split(r"^## (.+)$", read(path), flags=re.MULTILINE)
            self.assertEqual(parts[1::2], SECTIONS, name)
            for index in range(1, len(parts), 2):
                self.assertRegex(parts[index + 1], re.compile(r"^- \S", re.MULTILINE), f"{name}: {parts[index]}")

    def test_no_pack_or_agent_file_uses_a_job_title_persona(self):
        for path in [*self.packs.values(), *agent_files().values()]:
            text = read(path).lower()
            for phrase in PERSONAS:
                self.assertNotIn(phrase, text, os.path.relpath(path, ROOT))

    def test_agents_that_apply_packs_say_so(self):
        agents = agent_files()
        for name in APPLY_PACKS:
            self.assertIn(name, agents)
            self.assertIn("check pack", read(agents[name]).lower(), name)

    def test_findings_agents_are_read_only_and_the_orchestrator_saves_their_reply(self):
        agents = agent_files()
        for name in ("spec-critic", "plan-challenger", "security-reviewer", "reviewer"):
            text = read(agents[name])
            tools = re.search(r"^tools:(.*)$", text.split("---\n")[1], re.MULTILINE)
            self.assertIsNotNone(tools, name)
            granted = {tool.strip() for tool in tools.group(1).split(",")}
            self.assertNotIn("Edit", granted, name)
            self.assertNotIn("Write", granted, name)
            self.assertIn("your whole reply is the findings", text.lower(), name)
            self.assertIn("the orchestrator agent saves it", text, name)
            self.assertRegex(text, r"findings-\w+\.md", name)

    def test_sizing_flags_are_ones_the_sizing_check_parses_and_signals_compile(self):
        for name, area in self.areas.items():
            if "sizing" in area:
                self.assertIn(area["sizing"], SIZING_FLAGS, name)
            for signal in area["signals"]:
                re.compile(signal)


if __name__ == "__main__":
    unittest.main()
