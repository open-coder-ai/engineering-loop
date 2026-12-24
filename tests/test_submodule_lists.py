"""A submodule its .gitmodules file says to ignore is still on the lists of changed names."""
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import check_sizing
from guard_checks.gitchange import raw_diff

IGNORING = '[submodule "lib"]\n\tpath = lib\n\turl = ./lib\n\tignore = all\n'


class IgnoredSubmodule(unittest.TestCase):
    """A moved gitlink behind `ignore = all`."""

    def setUp(self):
        """Commit the module file and a gitlink, then move the gitlink."""
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        self.repo = os.path.realpath(outer.name)
        self.git("init", "-q", "-b", "main")
        write(self.repo, ".gitmodules", IGNORING)
        self.git("add", ".gitmodules")
        self.git("commit", "-q", "-m", "module file")
        first = self.git("rev-parse", "HEAD")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{first},lib")
        self.git("commit", "-q", "-m", "link")
        self.base = self.git("rev-parse", "HEAD")
        self.git("update-index", "--cacheinfo", f"160000,{self.base},lib")
        self.git("commit", "-q", "-m", "moved")
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        """Run git in the repo with a fixed identity and return its output."""
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def test_the_sizing_list_names_it(self):
        self.assertIn("lib", check_sizing.changed_files(self.repo, self.base, self.head))

    def test_the_guard_scan_names_it(self):
        self.assertIn("lib", [row[-1] for row in raw_diff(self.repo, self.base, self.head)])


if __name__ == "__main__":
    unittest.main()
