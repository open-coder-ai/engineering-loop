"""loop_paths.py set --init checks that the specs folder is outside the repo before it creates anything."""
import os
import tempfile
import unittest

from helpers import RepoCase, run_script


class InitContainment(RepoCase):
    """A real repository and a loop home in temp folders."""

    def test_init_inside_the_repo_refuses_and_creates_no_folder(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        specs = os.path.join(self.repo, "specs")
        code, _, err = run_script("loop_paths.py", "set", "--repo", self.repo, "--specs", specs, "--init",
                                  env={"ENGINEERING_LOOP_HOME": home.name})
        self.assertEqual(code, 2, err)
        self.assertIn("outside the production repo", err)
        self.assertFalse(os.path.exists(specs))
        self.assertEqual(os.listdir(home.name), [])

    def test_init_outside_the_repo_still_creates_the_specs_repo(self):
        home, outer = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(outer.cleanup)
        specs = os.path.join(outer.name, "specs")
        code, _, err = run_script("loop_paths.py", "set", "--repo", self.repo, "--specs", specs, "--init",
                                  env={"ENGINEERING_LOOP_HOME": home.name})
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.isdir(os.path.join(specs, ".git")))


if __name__ == "__main__":
    unittest.main()
