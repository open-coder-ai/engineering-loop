"""Tests that the project-lead skill leads every item through project_step.py and never does an item's or a person's step."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SKILL = os.path.join(PLUGIN, "skills", "project-lead", "SKILL.md")
STEP = 'project_step.py" '


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def flat(path):
    """Return a file's text with its line breaks and runs of spaces made single spaces."""
    return " ".join(read(path).split())


class ProjectLead(unittest.TestCase):
    """The skill that leads a project from the person's session."""

    def setUp(self):
        """Read the skill once."""
        self.text = flat(SKILL)

    def test_its_name_is_its_folder(self):
        self.assertIn("name: project-lead", read(SKILL).split("---\n", 2)[1].splitlines())

    def test_it_checks_then_starts_then_runs_each_item_then_finishes(self):
        order = ['check_backlog.py" verify-approval [project]', 'preflight.py" check [project]', STEP + "start",
                 STEP + "run --item [W00N]", STEP + "tip", STEP + "resume", 'project_run.py" finish',
                 'project_verify.py" check [project folder]']
        places = [self.text.index(step) for step in order]
        self.assertEqual(places, sorted(places))

    def test_each_item_runs_as_a_background_step_not_as_a_sub_agent(self):
        self.assertIn("as a background command with the longest timeout your tool allows", self.text)
        self.assertNotIn("item-worker", self.text)
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "agents")))

    def test_it_handles_each_exit_and_puts_unpark_to_the_person(self):
        for exit_line in ("exit 0: delivered", "exit 1, a stop it names", "exit 2: refused"):
            self.assertIn(exit_line, self.text)
        self.assertIn("project_run.py unpark --item [W00N] --repo [production repo]", self.text)
        self.assertIn("so the person allows it at the prompt", self.text)
        self.assertIn("run --item [R00N]", self.text)

    def test_it_never_moves_a_branch_runs_an_item_or_opens_the_final_pull_request(self):
        self.assertIn("never move the project branch yourself", self.text)
        self.assertIn("never run an item's work", self.text)
        self.assertIn("Only a person opens and merges the final pull request; you run neither", self.text)
        for command in ("git merge", "git push", "gh pr create", "gh pr merge", "claude -p",
                        "project_run.py\" start", "project_run.py\" resume"):
            self.assertNotIn(command, self.text)
        self.assertIsNone(re.search(r"project_step\.py\"? \w+ [^`]*--(?:gate-check|preflight|backlog-check)",
                                    self.text))


if __name__ == "__main__":
    unittest.main()
