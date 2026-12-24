"""One definition of a public interface: the same words wherever the sizing rule is told."""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")


def text(*parts):
    """Return a file's text with every run of white space as one space."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def definition():
    """Return the definition as lean.json holds it."""
    with open(os.path.join(PLUGIN, "scripts", "lean.json"), encoding="utf-8") as handle:
        return json.load(handle)["public_interface"]


class OneDefinition(unittest.TestCase):
    def test_the_rules_and_the_planner_point_to_it(self):
        self.assertIn("`scripts/lean.json` defines it", text(PLUGIN, "skills", "rules", "references", "agent-runs.md"))
        planner = text(PLUGIN, "skills", "plan", "agents", "planner-agent.md")
        self.assertIn("as `public_interface` in `lean.json` defines it", planner)
        self.assertIn("`scripts/lean.json`", text(PLUGIN, "skills", "plan", "SKILL.md"))


if __name__ == "__main__":
    unittest.main()
