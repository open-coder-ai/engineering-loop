"""The test and lint commands are part of what the person approved (fixture: quick_walk.py)."""
import os
import unittest

from helpers import write
from quick_walk import Walk, read

OLD = "python3 -m unittest discover -s tests -t ."
NEW = "python3 -c \"print('Ran 1 test in 0.001s'); print('OK')\""


class Commands(Walk):
    """The settings file's command lines, after the Allow."""

    def change(self):
        path = os.path.join(self.project, "engineering-loop.md")
        text = read(path)
        self.assertIn(OLD, text)
        write(self.project, "engineering-loop.md", text.replace(f"Unit tests: `{OLD}`", f"Unit tests: `{NEW}`"))

    def test_a_changed_test_command_is_not_run_before_the_person_approves_it(self):
        self.approved()
        self.change()
        out = self.q("build", code=2)
        self.assertNotIn("ran `", out)
        self.assertIn(OLD, out)
        self.assertIn(NEW, out)
        self.assertIn("check_backlog.py", out)

    def test_no_later_stage_runs_a_changed_command(self):
        spec = self.approved()
        self.build(spec)
        self.change()
        for stage in ("check-task", "verify", "red"):
            with self.subTest(stage):
                out = self.q(stage, code=2)
                self.assertNotIn("ran `", out)
                self.assertIn(NEW, out)

    def test_approved_again_the_new_command_runs(self):
        self.approved()
        self.change()
        out = self.q("build", code=2)
        self.allow(next(line.strip() for line in out.splitlines() if "check_backlog.py" in line))
        self.assertIn(f"ran `{NEW}`", self.q("build"))

    def test_the_brief_shows_the_commands_and_an_unchanged_line_asks_nothing(self):
        self.approved()
        out = self.q("brief")
        self.assertIn(OLD, out)
        self.assertIn(f"ran `{OLD}`", self.q("build"))


if __name__ == "__main__":
    unittest.main()
