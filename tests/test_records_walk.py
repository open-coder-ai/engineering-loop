"""A light run and a full run with the records inside the project, known by the saved link alone."""
import os
import unittest

import records_known
from full_walk import FIX_TASK, PLAN, FullWalk
from lean_walk import LeanWalk
from test_full_walk import FAILED, PASSED

FOLDER = ".engineering-loop"


class Inside:
    """A project whose records folder is its own `.engineering-loop/`."""

    def specs_repo(self):
        """Make the records repository inside the project."""
        return records_known.make(self)

    def setUp(self):
        super().setUp()
        del self.env["ENGINEERING_LOOP_SPECS"]
        records_known.known(self.env["ENGINEERING_LOOP_HOME"], self.repo, os.path.basename(self.project))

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
