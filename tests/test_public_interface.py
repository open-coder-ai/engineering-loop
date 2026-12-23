"""One definition of a public interface: the same words wherever the sizing rule is told."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
AGENTS = ("spec/agents/writer-agent.md", "spec/agents/critic-agent.md")


def text(*parts):
    """Return a file's text with every run of white space as one space."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def definition():
    """Return the definition as quick_path.json holds it."""
    with open(os.path.join(PLUGIN, "scripts", "quick_path.json"), encoding="utf-8") as handle:
        return json.load(handle)["public_interface"]


class OneDefinition(unittest.TestCase):
    def test_every_agent_that_judges_it_has_the_same_words(self):
        for name in AGENTS:
            with self.subTest(name):
                self.assertIn(definition(), text(PLUGIN, "skills", name))

    def test_the_rules_and_the_planner_point_to_it(self):
        self.assertIn("`scripts/quick_path.json` defines it", text(PLUGIN, "skills", "rules", "references", "agent-runs.md"))
        planner = text(PLUGIN, "skills", "plan", "agents", "planner-agent.md")
        self.assertIn("as `public_interface` in `quick_path.json` defines it", planner)
        self.assertIn("`scripts/quick_path.json`", text(PLUGIN, "skills", "plan", "SKILL.md"))

    def test_the_brief_has_one_compatibility_line_from_writer_to_approval(self):
        for name in (AGENTS[0], AGENTS[1], "quick/SKILL.md"):
            with self.subTest(name):
                said = text(PLUGIN, "skills", name)
                self.assertIn("Compatibility:", said)
                self.assertNotIn("Corrects:", said)


if __name__ == "__main__":
    unittest.main()
