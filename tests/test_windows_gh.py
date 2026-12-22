"""Tests that gh is run by the path PATH resolves to, so a Windows gh.cmd works, and that the stand-in is one."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, stand_in

sys.path.insert(0, SCRIPTS)
import check_author  # noqa: E402

LAUNCHER = os.path.join("C:\\", "tools", "gh.cmd")


class CheckAuthorResolvesGh(unittest.TestCase):
    """check_author.py runs the gh interpreter.present finds, as Windows CreateProcess would not find gh.cmd itself."""

    def test_the_command_is_the_resolved_path_and_the_answer_is_read(self):
        done = mock.Mock(returncode=0, stdout="write\n", stderr="")
        with mock.patch.object(check_author.interpreter, "present", return_value=LAUNCHER) as which, mock.patch.object(
                check_author.subprocess, "run", return_value=done) as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check_author.main(["acme/app", "dana"]), 0)
        which.assert_called_once_with("gh")
        self.assertEqual(run.call_args.args[0][:2], [LAUNCHER, "api"])
        self.assertIs(run.call_args.kwargs["shell"], False)

    def test_no_gh_on_path_is_not_trusted_and_nothing_runs(self):
        err = io.StringIO()
        with mock.patch.object(check_author.interpreter, "present", return_value=None), mock.patch.object(
                check_author.subprocess, "run") as run, contextlib.redirect_stderr(err):
            self.assertEqual(check_author.main(["acme/app", "dana"]), 1)
        run.assert_not_called()
        self.assertIn("could not run gh", err.getvalue())


class StandIn(unittest.TestCase):
    """The test stand-in hands back a path CreateProcess can start on Windows."""

    def test_on_windows_the_returned_path_is_the_cmd_launcher_and_elsewhere_the_script(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(os, "name", "nt"):
                path = stand_in(folder, "gh", "#!{python}\n")
            self.assertEqual(path, os.path.join(folder, "gh.cmd"))
            with open(path, encoding="utf-8") as handle:
                self.assertIn(f'"{sys.executable}" "%~dp0gh" %*', handle.read())
            self.assertTrue(os.path.isfile(os.path.join(folder, "gh")))
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(os, "name", "posix"):
                self.assertEqual(stand_in(folder, "gh", "#!{python}\n"), os.path.join(folder, "gh"))
            self.assertFalse(os.path.exists(os.path.join(folder, "gh.cmd")))


if __name__ == "__main__":
    unittest.main()
