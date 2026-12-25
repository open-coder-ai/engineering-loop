"""A light run and a full run with the records inside the project, known by the saved link alone."""
import os
import unittest

from full_walk import FIX_TASK, PLAN, FullWalk
from helpers import run_script, write
from lean_walk import LeanWalk
from test_full_walk import FAILED, PASSED

FOLDER = ".engineering-loop"


class Inside:
    """A project whose records folder is its own `.engineering-loop/`."""

    def specs_repo(self):
        """Make the records repository inside the project; return (it, this project's folder in it)."""
        specs = os.path.join(self.repo, FOLDER)
        os.mkdir(specs)
        write(self.repo, ".git/info/exclude", f"/{FOLDER}/\n")
        self.git("init", "-q", "-b", "main", repo=specs)
        write(specs, "README.md", "specs\n")
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "start", repo=specs)
        return specs, os.path.join(specs, os.path.basename(self.repo))

    def setUp(self):
        super().setUp()
        del self.env["ENGINEERING_LOOP_SPECS"]
        code, out, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--name",
                                    os.path.basename(self.project), env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)

    def kept_out(self):
        """Assert that no commit of the project and no line of its status names the records."""
        self.assertNotIn(FOLDER, self.git("log", "--all", "--name-only", "--format="))
        self.assertNotIn(FOLDER, self.git("status", "--porcelain", "--untracked-files=all"))


class Light(Inside, LeanWalk):
    """The light path."""

    def test_a_small_task_reaches_its_end(self):
        self.assertIn("The run is over.", self.small_task())
        self.kept_out()


class LightAlone(Light):
    """The same with no remote."""

    remote = False


class Full(Inside, FullWalk):
    """The full path."""

    def test_the_run_reaches_its_open_pull_request(self):
        self.start()
        self.spec()
        self.plan()
        self.baseline()
        self.first_task()
        self.verified(1, FAILED, 2)
        self.assertFalse(self.names["CHECKOUT"].startswith(self.repo), "the verify copy lies in the project")
        self.plan(PLAN + FIX_TASK, ("T01", "T02"))
        self.fix_task()
        self.branch_review()
        self.verified(2, PASSED, 3)
        self.py("verify_checkout.py", "clean CHECKOUT")
        self.ship()
        with open(os.path.join(self.top, "run-summary.md"), encoding="utf-8") as handle:
            self.assertIn("PR open #7", handle.read())
        self.kept_out()


if __name__ == "__main__":
    unittest.main()
