"""Tests for the clean-up items D1 made to the driver's checks: what a check that could not run is read as."""
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from helpers import SCRIPTS, RepoCase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import check_tests_locked  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402


class GateCrash(RepoCase):
    """C3: a check that raises is 'could not check' (exit 2), which the driver reads as Refused, not 'refused' (1)."""

    def run_check(self, error):
        """Run `check merge` with the rules raising error; return (exit code, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(loop_gate, "check", side_effect=error), redirect_stdout(out), redirect_stderr(err):
            code = loop_gate.main(["check", "merge", "--repo", self.repo])
        return code, err.getvalue()

    def test_an_unexpected_exception_exits_2_and_says_what_it_was(self):
        for error in (loop_paths.NotSet("cannot read item.json"), ValueError("bad"), OSError("disk"),
                      KeyError("task")):
            with self.subTest(error=type(error).__name__):
                code, message = self.run_check(error)
                self.assertEqual(code, 2)
                self.assertIn(type(error).__name__, message)

    def test_a_check_that_cannot_be_made_still_exits_2(self):
        self.assertEqual(self.run_check(loop_gate.CannotCheck("no git"))[0], 2)

    def test_a_system_exit_is_not_swallowed(self):
        with self.assertRaises(SystemExit):
            self.run_check(SystemExit(3))


class LockCheckExit(RepoCase):
    """C4: check_tests_locked's helpers end with stop(), a SystemExit; the driver turns it into Refused."""

    def test_a_stop_inside_the_project_lock_check_is_a_refusal_not_an_exit(self):
        with mock.patch.object(check_tests_locked, "project_lock_problems", side_effect=SystemExit(2)):
            with self.assertRaises(project_run.Refused) as caught:
                project_run.lock_refusal({"production": self.repo}, os.path.join(self.repo, "001-a"), "HEAD")
        self.assertIn("could not be checked", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
