"""Agents with Bash are told the gate's don'ts; agents that write a named file read it first."""
import glob
import os
import re
import unittest

from helpers import SCRIPTS

SKILLS = os.path.join(SCRIPTS, "..", "skills")
DONT = "- Use command substitution or backticks; build a path into the specs repo from a variable or a loop word; write a script"


def _agents():
    for path in sorted(glob.glob(os.path.join(SKILLS, "*", "agents", "*.md"))):
        with open(path, encoding="utf-8") as handle:
            yield os.path.basename(path), handle.read()


def _read(*parts):
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return handle.read()


class AgentText(unittest.TestCase):
    """The text each agent is started with."""

    def test_every_agent_with_bash_carries_the_gate_donts(self):
        seen = 0
        for name, text in _agents():
            tools = re.search(r"^tools: (.*)$", text, re.M).group(1)
            if "Bash" in tools.split(", "):
                seen += 1
                self.assertIn(DONT, text, name)
                self.assertLess(text.index("## You must not"), text.index(DONT), name)
        self.assertGreaterEqual(seen, 7)

    def test_writers_of_a_named_file_read_it_first(self):
        for name, needle in (("plan/agents/plan-reviewer-agent.md", "plan-review.json` first when it exists"),
                             ("verify/agents/verifier-agent.md", "read it first when it exists"),
                             ("plan/agents/planner-agent.md", "read it first when it exists")):
            self.assertIn(needle, _read(*name.split("/")), name)

    def test_the_reviewer_never_reports_a_verdict_after_a_failed_write(self):
        self.assertIn("If the Write failed", _read("plan", "agents", "plan-reviewer-agent.md"))

    def test_the_plan_skill_moves_the_old_review_aside(self):
        self.assertIn("plan-review.prev.json", _read("plan", "SKILL.md"))

    def test_idea_to_pr_reads_the_reserved_feature_file_first(self):
        self.assertIn("read the `feature.md` it created", _read("idea-to-pr", "references/repository-features.md"))


if __name__ == "__main__":
    unittest.main()
