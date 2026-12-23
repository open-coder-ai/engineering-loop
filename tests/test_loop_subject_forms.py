"""Tests that the subjects the skills tell the loop to write are Conventional Commits, and that the text says so."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")

TYPES = "feat fix build chore ci docs style refactor perf test revert".split()
STAGE_WORDS = ["spec", "plan", "T05 tests locked", "verify", "run summary", "settings", "progress", "approval"]


def skill(*parts):
    """Return the text of a file under the plugin's skills folder."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


class SkillText(unittest.TestCase):
    """The skills spell each subject once, in the new form."""

    def test_each_skill_spells_its_subject_in_the_new_form(self):
        build, ship, rules = skill("build", "SKILL.md"), skill("ship", "SKILL.md"), skill("rules", "references", "specs-repo.md")
        self.assertIn('"test: [nnn] T[nn] tests: title"', skill("build", "references", "tests-first.md"))
        self.assertIn('"[type]: [nnn] T[nn] title"', build)
        self.assertIn('title "[type]: [nnn] [title]"', skill("ship", "references", "pull-request.md"))
        self.assertIn('commit -m "chore: notes [project] [nnn] [stage word]"', rules)

    def test_the_old_subject_forms_are_gone_from_the_skills(self):
        for name in ("build", "ship", "rules"):
            text = skill(name, "SKILL.md")
            for old in ('"[feature] T[nn]: title"', '"[feature] T[nn] tests: title"', 'title "[feature] [title]"',
                        '"[project] [feature]: [stage]"'):
                self.assertNotIn(old, text, f"{name}: {old}")

    def test_the_rules_skill_lists_every_type_and_every_stage_word(self):
        rules = skill("rules", "references", "specs-repo.md")
        self.assertIn(" ".join(TYPES), rules)
        for word in STAGE_WORDS:
            self.assertIn(f"`{word}`" if word != "T05 tests locked" else "`T[nn] tests locked`", rules)
        self.assertIn("`Commit subjects:`", rules)

    def test_the_templates_carry_the_type_line_and_the_setting(self):
        self.assertIn("- Type: [feat | fix | build | chore | ci | docs | style | refactor | perf | test | revert]",
                      skill("rules", "templates", "plan.md"))
        self.assertIn("- Commit subjects: [conventional | own]", skill("rules", "templates", "config.md"))


if __name__ == "__main__":
    unittest.main()
