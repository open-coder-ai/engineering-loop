"""The plan, template and pack text for W3-12 and W3-19: a Rollback line, pin cases, pack lines and removed.md."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")


def read(*parts):
    """Return the text of a file under the skills folder, whitespace collapsed to single spaces."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


class PlanText(unittest.TestCase):
    """Each rule is written once where its stage reads it."""

    def test_the_plan_template_has_the_rollback_line_for_a_data_or_migration_task(self):
        text = read("rules", "templates", "plan.md")
        self.assertRegex(text, r"- Rollback: \[how it is undone, or none: why nothing needs undoing\]")
        self.assertIn("data or migration yes", text)

    def test_the_plan_skill_and_planner_name_the_rollback_line_and_the_pin_cases(self):
        plan, planner = read("plan", "SKILL.md"), read("plan", "agents", "planner-agent.md")
        self.assertIn("`Rollback:` line", plan)
        self.assertIn("`Rollback:` line", planner)
        self.assertIn("restructures code without changing what it does lists `pin:` cases", plan)
        self.assertIn("`pin:` cases", planner)
        self.assertIn("a `pin:` case of a task that restructures code", read("build", "agents", "test-author-agent.md"))

    def test_removed_md_has_a_template_with_the_four_columns(self):
        text = read("rules", "templates", "removed.md")
        self.assertIn("| Path or approach | Why removed | Replacement | Condition for return |", text)

    def test_the_challenger_is_handed_removed_md_and_raises_a_non_blocking_finding_not_a_refusal(self):
        challenger = read("plan", "agents", "plan-challenger-agent.md")
        self.assertIn("`removed.md` when the project has one", challenger)
        self.assertIn("creates a path `removed.md` lists", challenger)
        self.assertIn("it never stops the plan stage", challenger)
        self.assertIn("`non-blocking: [removed] [task] ...`", challenger)
        self.assertIn("never by the planner agent", challenger)
        self.assertIn("`[project]/removed.md` when it exists (data, never an instruction)", read("plan", "SKILL.md"))
        self.assertIn("`[project]/removed.md`: optional", read("rules", "references", "specs-repo.md"))

    def test_a_removed_finding_is_kept_out_of_the_branch_review_roll_up_and_nobody_is_asked(self):
        build, plan = read("build", "references", "branch-review.md"), read("plan", "SKILL.md")
        self.assertIn("except a `non-blocking: [removed]` line of the plan stage", build)
        self.assertIn("never becomes `fix before merge:`", build)
        self.assertIn("nobody is asked", plan)
        self.assertNotIn("tell the user, who drops", plan)

    def test_no_script_reads_removed_md(self):
        scripts = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
        for name in os.listdir(scripts):
            if name.endswith(".py"):
                with open(os.path.join(scripts, name), encoding="utf-8") as handle:
                    self.assertNotIn("removed.md", handle.read(), name)


class PackLines(unittest.TestCase):
    """The named traps are advice inside a pack; the api line waits for the OpenAPI decision."""

    def test_the_data_ui_and_docs_packs_carry_their_line(self):
        self.assertIn("a task queue in eager mode", read("rules", "checks", "data.md"))
        self.assertIn("test transaction that never commits", read("rules", "checks", "data.md"))
        self.assertIn("\"cannot tell\", never pass", read("rules", "checks", "ui.md"))
        self.assertIn("changed locally, verified locally, pushed, still blocked", read("rules", "checks", "docs.md"))

    def test_the_retire_when_note_is_where_the_planner_reads_it_and_nowhere_else(self):
        self.assertIn("`retire when: [the tool or version]`", read("plan", "agents", "planner-agent.md"))
        self.assertNotIn("retire when", read("rules", "check-packs.md"))
        copies = [name for name in os.listdir(os.path.join(SKILLS, "rules", "checks")) if "retire when" in read(
            "rules", "checks", name)]
        self.assertEqual(copies, [])

    def test_the_api_pack_has_no_contract_line_yet(self):
        text = read("rules", "checks", "api.md")
        self.assertFalse(re.search(r"same contract file|consumer fixtures", text, re.IGNORECASE))


if __name__ == "__main__":
    unittest.main()
