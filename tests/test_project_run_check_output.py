"""Tests for project_run.check_run: a failing check's own output is named in the stop and saved whole in a file."""
import contextlib
import io
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_run_failure  # noqa: E402

FAKE = '''import sys
print("pass     1 approval: approval.json matches")
print("fail     6 commands: `make test` exited 1; a person must fix it")
print("pass     7 programs: none")
print("preflight: 5 pass, 1 fail, 7 skipped")
sys.exit({code})
'''


class CheckOutput(unittest.TestCase):
    """A fake preflight that fails check 6 makes the stop name check 6 and keep the whole output."""

    def setUp(self):
        """Make a context with a sessions folder and a fake check that prints preflight-shaped lines."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = folder.name
        self.ctx = {"sessions_dir": os.path.join(self.tmp, "sessions"), "project_dir": self.tmp,
                    "layout": 1, "split": None, "folder": self.tmp}

    def fake(self, code):
        """Return the command line of the fake check, which exits with this code."""
        return [sys.executable, write(self.tmp, f"fake{code}.py", FAKE.format(code=code))]

    def run_check(self, argv):
        """Run check_run on argv; return (the Stopped reason, what it printed on stderr)."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(project_run.Stopped) as caught:
            project_run.check_run(self.ctx, argv, "preflight", 60)
        return str(caught.exception), err.getvalue()

    def test_a_failing_check_names_check_6_in_the_reason_and_shows_the_lines_on_the_console(self):
        reason, console = self.run_check(self.fake(1))
        self.assertIn("preflight no longer passes (check 6: commands)", reason)
        self.assertIn("preflight-output.txt", reason)
        self.assertNotIn("exited 1", reason)  # no raw output line in what is published
        self.assertIn("preflight: fail     6 commands: `make test` exited 1", console)
        self.assertIn("preflight: preflight: 5 pass, 1 fail", console)
        self.assertNotIn("pass     1 approval", console)
        with open(os.path.join(self.ctx["sessions_dir"], "preflight-output.txt"), encoding="utf-8") as handle:
            saved = handle.read()
        self.assertIn("pass     1 approval", saved)
        self.assertIn("pass     7 programs", saved)

    def test_the_reason_has_no_absolute_path(self):
        reason, _ = self.run_check(self.fake(1))
        self.assertNotIn(self.tmp, reason)
        self.assertNotIn(os.sep + "sessions", reason)

    def test_a_passing_check_raises_nothing_and_saves_nothing(self):
        project_run.check_run(self.ctx, self.fake(0), "preflight", 60)
        self.assertFalse(os.path.exists(self.ctx["sessions_dir"]))

    def test_a_check_that_cannot_run_is_still_refused(self):
        with self.assertRaises(project_run.Refused):
            project_run.check_run(self.ctx, [os.path.join(self.tmp, "no-such-program")], "preflight", 60)

    def test_the_stop_still_asks_a_person_to_fix_it(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(project_run.Stopped) as caught:
            project_run.check_run(self.ctx, self.fake(1), "preflight", 60)
        self.assertIn("fix what it reports", caught.exception.needs)

    def test_a_crash_shows_its_last_lines_on_the_console_only_and_stderr_is_captured(self):
        crash = write(self.tmp, "crash.py", "import sys\nprint('starting')\nraise ValueError('AWS_SECRET=abc')\n")
        reason, console = self.run_check([sys.executable, crash])
        self.assertIn("ValueError: AWS_SECRET=abc", console)
        self.assertNotIn("AWS_SECRET", reason)
        self.assertIn("no check named", reason)
        with open(os.path.join(self.ctx["sessions_dir"], "preflight-output.txt"), encoding="utf-8") as handle:
            self.assertIn("Traceback", handle.read())

    def test_a_silent_failure_says_it_printed_nothing_on_the_console(self):
        quiet = write(self.tmp, "quiet.py", "import sys\nsys.exit(1)\n")
        _, console = self.run_check([sys.executable, quiet])
        self.assertIn("(it printed nothing)", console)

    def test_the_console_is_capped_in_lines_and_width(self):
        noisy = write(self.tmp, "noisy.py", "import sys\nfor n in range(40):\n    print('fail %2d x: ' % n + 'y' * 500)\n"
                      "sys.exit(1)\n")
        reason, console = self.run_check([sys.executable, noisy])
        shown = [line for line in console.splitlines() if line.startswith("preflight: ")]
        self.assertEqual(len(shown), project_run_failure.LINES)
        self.assertTrue(all(len(line) <= len("preflight: ") + project_run_failure.WIDTH for line in shown))
        self.assertLess(len(reason), 600)


if __name__ == "__main__":
    unittest.main()
