"""Tests what the hook leaves behind where there is nothing to hold, and a push of every branch."""
import os
import unittest

from test_project_rules_act import PUSH, Fixture, git
from test_project_rules_hook import Session

EVERY = ("git push --all", "git push --all origin", "git push origin --all", "git push --mirror",
         "git push --mirror origin", "git push --branches origin")


class Nothing(Session):
    """What is written where no rule is."""

    def test_a_repository_without_the_rule_files_leaves_nothing_behind(self):
        repo = self.make({"a.txt": "x"})
        for command in ("ls", "git push -f origin main", "git commit -m x", "npm install a"):
            self.assertIsNone(self.bash(repo, command))
            self.assertIsNone(self.bash(repo, command, name="PostToolUse"))
        self.assertIsNone(self.change(repo, "a.txt"))
        self.assertIsNone(self.send("Stop", repo, last_assistant_message="Done."))
        self.assertEqual(os.listdir(self.home), [])

    def test_rule_files_without_a_rule_write_no_session_record(self):
        repo = self.make({"README.md": "Words about the project.\n", "a.txt": "x"})
        self.assertIsNone(self.bash(repo, "git push -f origin main"))
        self.assertIsNone(self.change(repo, "a.txt"))
        self.assertEqual(os.listdir(self.home), ["rules-cache"])  # what was read is kept, so it is not read each time


class EveryBranch(Fixture):
    """A push of every branch moves main only when main is ahead of where the remote has it."""

    def test_it_is_asked_once_main_is_ahead_or_the_line_commits_first(self):
        repo = self.make({"README.md": PUSH})
        self.asks(repo, EVERY, [])
        self.asks(repo, [f"git commit -q -m x && {one}" for one in EVERY], [("push", "ask")])
        git(repo, "commit", "-q", "--allow-empty", "-m", "more")
        self.asks(repo, EVERY, [("push", "ask")])


if __name__ == "__main__":
    unittest.main()
