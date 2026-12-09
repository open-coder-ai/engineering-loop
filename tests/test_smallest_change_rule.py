"""The smallest-change rule (SM1): each agent file that must carry it does, as subagents do not inherit session rules."""
import os
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
EXEMPT = ("trust boundary", "security", "data loss", "accessibility")


def read(*parts):
    """Return the text of a file under the skills folder, line breaks folded to single spaces."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


class SmallestChangeRule(unittest.TestCase):
    """Reuse: is written and checked in plan; excess: is raised in review, non-blocking, with its exemptions."""

    def test_every_build_stage_agent_file_carries_the_rule(self):
        for name in ("implementer-agent.md", "builder-agent.md"):
            text = read("build", "agents", name)
            self.assertIn("`Reuse:`", text, name)
            self.assertIn("smallest change", text, name)
        reviewer = read("build", "agents", "reviewer-agent.md")
        self.assertIn("`excess:`", reviewer)
        self.assertIn("findings-format.md", reviewer)

    def test_planner_records_reuse_and_smallest_for_each_task(self):
        text = read("plan", "agents", "planner-agent.md")
        self.assertIn("`Reuse:`", text)
        self.assertIn("`Smallest:`", text)

    def test_plan_template_has_both_lines_in_a_task(self):
        task = read("rules", "templates", "plan.md").split("### T01")[1]
        self.assertIn("- Reuse:", task)
        self.assertIn("- Smallest:", task)

    def test_plan_stage_refuses_a_task_with_no_reuse(self):
        text = read("plan", "SKILL.md")
        self.assertIn("`Reuse:`", text)
        self.assertIn("PLAN GAP", text.split("`Reuse:`")[1])

    def test_excess_is_non_blocking_and_names_what_it_never_covers(self):
        text = read("rules", "findings-format.md").lower()
        section = text.split("`excess:`")[1]
        self.assertIn("non-blocking", section[:200])
        for word in EXEMPT:
            self.assertIn(word, section, word)

    def test_one_caller_wrapper_is_named_and_validation_is_not_raised(self):
        text = read("rules", "findings-format.md").lower()
        self.assertIn("one caller", text)
        self.assertIn("never raised against", text)


if __name__ == "__main__":
    unittest.main()
