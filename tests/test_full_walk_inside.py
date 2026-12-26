"""The full path from the spec to an open pull request with its notes in the project, where a new setup puts them: every
step goes through, nothing is ever put back, and no commit of the project holds a note."""
import os
import subprocess
import unittest

import records_known
import test_full_walk
from full_inside import FullInside
from helpers import SH


class Inside(FullInside, test_full_walk.Walk):
    """The same run as test_full_walk's, inside."""

    def sh(self, line, code=0):
        """Type a line; honest work never meets the words that something was put back."""
        out = super().sh(line, code)
        self.assertNotIn("were put back", out)
        return out

    def test_the_run_reaches_its_open_pull_request(self):
        super().test_the_run_reaches_its_open_pull_request()
        self.assertNotIn(records_known.FOLDER, self.git("log", "--all", "--name-only", "--format="))
        self.assertNotIn(records_known.FOLDER, self.git("status", "--porcelain", "--untracked-files=all"))


class AfterASweep(FullInside, test_full_walk.Walk):
    """The same run, with the whole folder of notes deleted after the first task: what is put back is whole enough to
    go on with the verify stage, a failed verify and its fix task, to the open pull request."""

    def verified(self, cycle, number, passed):
        """Delete the notes before the first verify stage, and go on as if nothing was known of it."""
        if cycle == 1:
            subprocess.run([SH, "-c", f"rm -rf {records_known.FOLDER}"], cwd=self.repo, check=True)
            self.assertFalse(os.path.exists(self.specs))
        super().verified(cycle, number, passed)


if __name__ == "__main__":
    unittest.main()
