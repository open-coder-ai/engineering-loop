"""A light run with the records inside the project, known by the saved link alone."""
import os
import unittest

import records_known
from lean_walk import LeanWalk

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


if __name__ == "__main__":
    unittest.main()
