"""The options git 2.56 added to the commands the reader's tables hold are read with their values, and an abbreviation
that only git 2.56 finds ambiguous is read as the option an older git takes it for."""
import sys
import unittest

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_gitargs  # noqa: E402


class NewerGitOptions(unittest.TestCase):
    """git 2.56.1's checkout, restore, branch and add options (its builtin/*.c against 2.43.0's)."""

    def read(self, word, *args):
        """Return the reader's Read of a git command's arguments."""
        return gate_gitargs.read(word, list(args))

    def test_unified_takes_the_next_word_as_its_value(self):
        for word in ("checkout", "restore", "add"):
            for args in (("-U", "3", "-p", "x"), ("--unified", "3", "-p", "x"), ("-U3", "-p", "x"),
                         ("--inter-hunk-context", "2", "-p", "x")):
                found = self.read(word, *args)
                self.assertEqual((found.unreadable, found.operands), ([], ["x"]), (word, args))

    def test_the_new_flags_are_read_and_take_no_value(self):
        for word, flag in (("checkout", "--auto-advance"), ("checkout", "--no-auto-advance"),
                           ("add", "--auto-advance"), ("add", "--resolved"), ("branch", "--dry-run")):
            found = self.read(word, flag, "x")
            self.assertEqual((found.unreadable, found.operands), ([], ["x"]), (word, flag))

    def test_the_new_branch_filters_take_a_value(self):
        for flag in ("--forked", "--delete-merged"):
            found = self.read("branch", flag, "origin/*", "x")
            self.assertEqual((found.unreadable, found.operands), ([], ["x"]), flag)
            self.assertIn((flag[2:], "origin/*"), found.options)

    def test_an_abbreviation_ambiguous_only_in_git_256_is_read_as_older_git_reads_it(self):
        found = self.read("branch", "--del", "loop/002-next")
        self.assertEqual((found.unreadable, found.operands), ([], ["loop/002-next"]))
        self.assertIn(("delete", None), found.options)
        self.assertEqual(self.read("branch", "--delete-m", "origin/*").options, [("delete-merged", "origin/*")])


class DeleteMerged(base.Blind):
    """git 2.56's branch --delete-merged deletes the branches a pattern matches, so it is refused as a branch delete."""

    COMMANDS = ("git branch --delete-merged 'origin/*'", "git branch --delete-merged='origin/*'",
                "git branch --delete-m=origin/main", "git branch --delete-merged origin/main --dry-run")

    def test_G3_delete_merged_is_refused_in_a_known_repo_and_in_an_item_sessions_other_repos(self):
        for command in self.COMMANDS:
            self.assertIn("a loop branch and the default branch move only", self.hook(command) or "", command)
        item = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}
        for command in self.COMMANDS:
            command = command.replace("git branch", f"git -C {self.plain} branch")
            self.assertIn("--delete-merged", self.hook(command, env=item) or "", command)

    def test_G3_the_read_only_branch_filters_stay_silent(self):
        for command in ("git branch --forked=origin/main", "git branch --forked origin/main", "git branch --dry-run",
                        "git branch --list --forked='origin/*'"):
            self.assertIsNone(self.hook(command), command)


if __name__ == "__main__":
    unittest.main()
