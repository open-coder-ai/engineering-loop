"""Tests for the clean-up items D1 made to the driver's checks: what a check that could not run is read as."""
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from helpers import SCRIPTS, RepoCase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
