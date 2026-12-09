"""Tests that the subjects the skills tell the loop to write are Conventional Commits, and that the text says so."""
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import GIT_IDENTITY, SCRIPTS, run_script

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
        build, ship, rules = skill("build", "SKILL.md"), skill("ship", "SKILL.md"), skill("rules", "SKILL.md")
        self.assertIn('"test: [nnn] T[nn] tests: title"', build)
        self.assertIn('"[type]: [nnn] T[nn] title"', build)
        self.assertIn('title "[type]: [nnn] [title]"', ship)
        self.assertIn('commit -m "chore: notes [project] [nnn] [stage word]"', rules)

    def test_the_old_subject_forms_are_gone_from_the_skills(self):
        for name in ("build", "ship", "rules"):
            text = skill(name, "SKILL.md")
            for old in ('"[feature] T[nn]: title"', '"[feature] T[nn] tests: title"', 'title "[feature] [title]"',
                        '"[project] [feature]: [stage]"'):
                self.assertNotIn(old, text, f"{name}: {old}")

    def test_the_rules_skill_lists_every_type_and_every_stage_word(self):
        rules = skill("rules", "SKILL.md")
        self.assertIn(" ".join(TYPES), rules)
        for word in STAGE_WORDS:
            self.assertIn(f"`{word}`" if word != "T05 tests locked" else "`T[nn] tests locked`", rules)
        self.assertIn("`Commit subjects:`", rules)

    def test_the_templates_carry_the_type_line_and_the_setting(self):
        self.assertIn("- Type: [feat | fix | build | chore | ci | docs | style | refactor | perf | test | revert]",
                      skill("rules", "templates", "plan.md"))
        self.assertIn("- Commit subjects: [conventional | own]", skill("rules", "templates", "config.md"))


class Written(unittest.TestCase):
    """Subjects as the skills render them, read by commit_subjects.py."""

    def report(self, subjects):
        """Commit the subjects in a new repository and return the script's output over them."""
        with tempfile.TemporaryDirectory() as folder:
            repo = os.path.realpath(folder)
            env = {**os.environ, **GIT_IDENTITY}
            for message in ["root", *subjects]:
                args = ["git", "-C", repo, "-c", "commit.gpgsign=false"]
                if message == "root":
                    subprocess.run([*args, "init", "-q", "-b", "main"], check=True, env=env)
                subprocess.run([*args, "commit", "-q", "--allow-empty", "-m", message], check=True, env=env)
            base = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD~%d" % len(subjects)], check=True, env=env,
                                  capture_output=True, text=True).stdout.strip()
            code, out, _ = run_script("commit_subjects.py", repo, "--range", f"{base}..HEAD")
        return code, out

    def test_a_run_written_with_the_new_text_has_no_non_conforming_subject(self):
        subjects = [f"chore: notes demo 006 {word}" for word in STAGE_WORDS]
        subjects += ["test: 006 T05 tests: README mentions tag management", "docs: 006 T05 README documents tags"]
        subjects += [f"{kind}: 006 T0{number} a task of that type" for number, kind in enumerate(TYPES, 1)]
        subjects += ["feat: 006 add tag management", "test: [tag-mgmt] T05 tests: x"]
        code, out = self.report(subjects)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"0 of {len(subjects)} subjects in {out.split(' in ')[1].split(' are ')[0]} are not "
                              "Conventional Commits headers\n")

    def test_the_old_forms_are_still_listed(self):
        old = ["[006] T05 tests: x", "006 T05: x", "006 README documents tags", "demo 006: spec"]
        code, out = self.report(old)
        self.assertEqual(code, 0)
        self.assertTrue(out.rstrip().endswith("are not Conventional Commits headers"), out)
        self.assertIn(f"{len(old)} of {len(old)} subjects", out)


if __name__ == "__main__":
    unittest.main()
