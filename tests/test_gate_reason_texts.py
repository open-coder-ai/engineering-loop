"""The gate's "cannot check" reasons for a repo git cannot read name the folder, git's reason and the one action."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402


class ReasonTexts(unittest.TestCase):
    """stuck_repo, which every refusal and `check commit` or `check push` quotes, says what a person does."""

    def setUp(self):
        """A real repository in a folder of its own."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.dot_git = os.path.join(self.repo, ".git")

    def git_says(self, **environment):
        """Return the first line git prints for this folder."""
        with mock.patch.dict(os.environ, environment):
            result = subprocess.run(["git", "-C", self.repo, "rev-parse", "--git-dir"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr.splitlines()[0]

    def reason(self, **environment):
        """Return why the gate says it cannot check this folder, and assert that it is one line."""
        with mock.patch.dict(os.environ, environment):
            why = loop_gate.stuck_repo(self.repo)
        self.assertTrue(why)
        self.assertEqual(why.splitlines(), [why])
        return why

    def assert_text(self, why, folder, said, remedy):
        """Assert the reason names the folder, quotes git's own line and gives the action."""
        for part in (folder, said, remedy):
            self.assertIn(part, why)

    def test_dubious_ownership_gives_the_safe_directory_command(self):
        said = f"fatal: detected dubious ownership in repository at '{self.repo}'"
        with mock.patch.object(loop_paths, "run_git", return_value=(128, "", said)):
            why = self.reason()
        remedy = f"a person has to run git config --global --add safe.directory {self.repo}"
        self.assert_text(why, self.repo, said, remedy)

    def test_a_git_file_pointing_at_a_missing_path_says_what_to_restore_or_delete(self):
        shutil.rmtree(self.dot_git)
        with open(self.dot_git, "w", encoding="utf-8") as handle:
            handle.write("gitdir: ../gone/worktrees/w\n")
        said = self.git_says()
        missing = os.path.join(self.repo, "../gone/worktrees/w")
        remedy = f"a person has to restore that folder or delete the file {self.dot_git}"
        self.assert_text(self.reason(), missing, said, remedy)

    def test_a_link_loop_says_to_delete_the_link(self):
        shutil.rmtree(self.dot_git)
        os.symlink(".git", self.dot_git)
        said = self.git_says()
        remedy = "a person has to delete that link and restore the repo there"
        self.assert_text(self.reason(), self.dot_git, said, remedy)

    def test_an_empty_git_folder_says_to_delete_it_and_clone_again(self):
        shutil.rmtree(self.dot_git)
        os.mkdir(self.dot_git)
        said = self.git_says()
        self.assert_text(self.reason(), self.dot_git, said, "a person has to delete it and restore the repo there")

    def test_a_head_that_is_a_folder_says_what_to_write_in_its_place(self):
        head = os.path.join(self.dot_git, "HEAD")
        os.remove(head)
        os.mkdir(head)
        said = self.git_says()
        self.assert_text(self.reason(), head, said, "a person has to delete that folder and write the branch it names")

    def test_git_dir_is_named_as_an_environment_variable_to_unset(self):
        named = os.path.join(self.repo, "no-such-git-dir")
        said = self.git_says(GIT_DIR=named)
        remedy = "a person has to unset GIT_DIR or set it to the .git folder of a repo"
        self.assert_text(self.reason(GIT_DIR=named), named, said, "the GIT_DIR environment variable names")
        self.assertIn(remedy, self.reason(GIT_DIR=named))


if __name__ == "__main__":
    unittest.main()
