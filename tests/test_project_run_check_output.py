"""Tests for project_run.check_run: a failing check's own output is named in the stop and saved whole in a file."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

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

    def test_a_failing_check_names_the_failing_line_and_the_file_with_everything(self):
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_run(self.ctx, self.fake(1), "preflight", 60)
        reason = str(caught.exception)
        self.assertIn("preflight no longer passes", reason)
        self.assertIn("fail     6 commands", reason)
        self.assertIn("preflight: 5 pass, 1 fail", reason)
        self.assertNotIn("pass     1 approval", reason)
        path = os.path.join(self.ctx["sessions_dir"], "preflight-output.txt")
        self.assertIn(path, reason)
        with open(path, encoding="utf-8") as handle:
            saved = handle.read()
        self.assertIn("pass     1 approval", saved)
        self.assertIn("pass     7 programs", saved)

    def test_a_passing_check_raises_nothing_and_saves_nothing(self):
        project_run.check_run(self.ctx, self.fake(0), "preflight", 60)
        self.assertFalse(os.path.exists(self.ctx["sessions_dir"]))

    def test_a_check_that_cannot_run_is_still_refused(self):
        with self.assertRaises(project_run.Refused):
            project_run.check_run(self.ctx, [os.path.join(self.tmp, "no-such-program")], "preflight", 60)

    def test_the_stop_still_asks_a_person_to_fix_it(self):
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_run(self.ctx, self.fake(1), "preflight", 60)
        self.assertIn("fix what it reports", caught.exception.needs)

    def test_a_crash_shows_the_last_lines_of_the_traceback_and_stderr_is_captured(self):
        crash = write(self.tmp, "crash.py", "import sys\nprint('starting')\nraise ValueError('the real cause')\n")
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_run(self.ctx, [sys.executable, crash], "preflight", 60)
        reason = str(caught.exception)
        self.assertIn("ValueError: the real cause", reason)
        self.assertNotIn("it printed no fail line", reason)
        with open(os.path.join(self.ctx["sessions_dir"], "preflight-output.txt"), encoding="utf-8") as handle:
            self.assertIn("Traceback", handle.read())

    def test_a_silent_failure_says_it_printed_nothing(self):
        quiet = write(self.tmp, "quiet.py", "import sys\nsys.exit(1)\n")
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_run(self.ctx, [sys.executable, quiet], "preflight", 60)
        self.assertIn("it printed nothing", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
