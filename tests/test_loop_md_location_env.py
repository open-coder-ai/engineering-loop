"""A caller's GIT_WORK_TREE and GIT_COMMON_DIR do not move a loop_md read to another folder (review C-L item 13); a
read with no such variable, with a GIT_DIR naming the folder's own repo, or with objects kept elsewhere is unchanged."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_md  # noqa: E402


class LocationLeaks(RepoCase):
    """Two repositories, each with one untracked file named for it."""

    def setUp(self):
        """Make `self.repo` (mine.txt) and another repository (other-repo-file.txt), both untracked."""
        super().setUp()
        write(self.repo, "mine.txt", "mine\n")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.other = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", "-b", "main", self.other], check=True)
        write(self.other, "other-repo-file.txt", "other\n")
        self.clean = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}

    def listed(self, **variables):
        """Return loop_md.untracked(self.repo) with these GIT_* variables in the caller's environment."""
        with mock.patch.dict(os.environ, {**self.clean, **variables}, clear=True):
            return sorted(loop_md.untracked(self.repo))

    def test_the_caller_s_work_tree_does_not_list_another_folders_files(self):
        self.assertEqual(self.listed(), ["mine.txt"])
        self.assertEqual(self.listed(GIT_WORK_TREE=self.other), ["mine.txt"])

    def test_the_caller_s_common_dir_is_dropped_too(self):
        self.assertEqual(self.listed(GIT_COMMON_DIR=os.path.join(self.other, ".git")), ["mine.txt"])

    def test_the_read_env_keeps_neither_when_no_git_dir_names_the_repo(self):
        with mock.patch.dict(os.environ, {**self.clean, "GIT_WORK_TREE": self.other, "GIT_COMMON_DIR": "x"},
                             clear=True):
            env = loop_md.read_env(self.repo)
        for name in ("GIT_WORK_TREE", "GIT_COMMON_DIR"):
            self.assertFalse(name in env, name)  # never assertNotIn: its message prints the whole environment

    def test_an_object_folder_kept_elsewhere_is_still_read(self):
        store = os.path.join(self.other, "store")
        with mock.patch.dict(os.environ, {**self.clean, "GIT_OBJECT_DIRECTORY": store}, clear=True):
            self.assertEqual(loop_md.read_env(self.repo).get("GIT_OBJECT_DIRECTORY"), store)

    def test_a_git_dir_naming_the_folders_own_repo_keeps_its_work_tree(self):
        own = os.path.join(self.repo, ".git")
        self.assertEqual(self.listed(GIT_DIR=own, GIT_WORK_TREE=self.repo), ["mine.txt"])
        with mock.patch.dict(os.environ, {**self.clean, "GIT_DIR": own, "GIT_WORK_TREE": self.repo}, clear=True):
            env = loop_md.read_env(self.repo)
        self.assertEqual((env.get("GIT_DIR"), env.get("GIT_WORK_TREE")), (own, self.repo))


if __name__ == "__main__":
    unittest.main()
