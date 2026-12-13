"""W2-30 Part 2b: run_in_worktree.py runs one preflight-allowed command in the session's own work checkout, boxed."""
import json
import os
import shutil
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import run_in_checkout
import verify_box
import verify_checkout
import verify_folder

BOXED, WHY = verify_box.available()
ITEM, FEATURE, PROJECT = "ENGINEERING_LOOP_ITEM_SESSION", "ENGINEERING_LOOP_FEATURE", "CLAUDE_PROJECT_DIR"


class Session(unittest.TestCase):
    """An item session with its own work checkout, and python -c the one command the preflight allows."""

    def setUp(self):
        """Make the work checkout and the session's environment; nothing outside it is written by a test."""
        base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        self.work, self.other = (os.path.join(base, name) for name in ("work", "other"))
        os.mkdir(self.work)
        os.mkdir(self.other)
        self.env = {ITEM: "1", FEATURE: "feature-a", PROJECT: self.work,
                    run_in_checkout.ALLOWED: json.dumps([f"{sys.executable} -c"])}

    def run_it(self, *words, cwd=None, **env):
        """Run the helper from the work checkout (or cwd); return (exit code, error text)."""
        code, _, err = run_script("run_in_worktree.py", *words, cwd=cwd or self.work, env={**self.env, **env})
        return code, err

    def test_a_session_that_is_not_an_item_session_is_refused(self):
        code, err = self.run_it(sys.executable, "-c", "1", **{ITEM: "0"})
        self.assertEqual(code, 2, err)
        self.assertIn("not an item session", err)

    def test_a_session_with_no_feature_is_refused(self):
        code, err = self.run_it(sys.executable, "-c", "1", **{FEATURE: ""})
        self.assertEqual(code, 2, err)
        self.assertIn("no work checkout", err)

    def test_a_session_with_no_project_folder_is_refused(self):
        code, err = self.run_it(sys.executable, "-c", "1", **{PROJECT: ""})
        self.assertEqual(code, 2, err)
        self.assertIn("no work checkout", err)

    def test_a_project_folder_that_is_not_a_folder_is_refused(self):
        code, err = self.run_it(sys.executable, "-c", "1", **{PROJECT: os.path.join(self.work, "missing")})
        self.assertEqual(code, 2, err)
        self.assertIn("is not a folder", err)

    def test_a_working_folder_outside_the_work_checkout_is_refused(self):
        code, err = self.run_it(sys.executable, "-c", "1", cwd=self.other)
        self.assertEqual(code, 2, err)
        self.assertIn("is not the session's work checkout", err)

    def test_a_recorded_verify_checkout_is_refused_and_sent_to_run_in_checkout(self):
        os.makedirs(os.path.join(self.work, ".git"))
        write(os.path.join(self.work, ".git"), verify_checkout.MARKER, "abc 1\n")
        code, err = self.run_it(sys.executable, "-c", "1")
        self.assertEqual(code, 2, err)
        self.assertIn("run its commands through run_in_checkout.py", err)

    def test_a_folder_mode_copy_is_refused_and_sent_to_run_in_checkout(self):
        write(self.work, verify_folder.MARKER, "token\n")
        code, err = self.run_it(sys.executable, "-c", "1")
        self.assertEqual(code, 2, err)
        self.assertIn("folder-mode verify copy", err)

    def test_no_command_is_refused(self):
        code, err = self.run_it()
        self.assertEqual(code, 2, err)
        self.assertIn("name the command to run", err)

    def test_a_command_the_preflight_does_not_allow_is_refused_unrun(self):
        code, err = self.run_it(sys.executable, "-m", "unittest")
        self.assertEqual(code, 2, err)
        self.assertIn("not a command the preflight allows", err)
        self.assertEqual(os.listdir(self.work), [])

    def test_an_allowed_command_runs_in_the_work_checkout_and_its_exit_code_is_passed_through(self):
        code, err = self.run_it(sys.executable, "-c",
                                "import sys; open('made.txt', 'w').close(); sys.exit(3)")
        self.assertEqual(code, 3, err)
        self.assertTrue(os.path.isfile(os.path.join(self.work, "made.txt")))

    @unittest.skipUnless(BOXED, f"the verify box is not available here: {WHY}")
    def test_a_write_outside_the_work_checkout_fails_in_the_box(self):
        inside = os.path.join(self.work, "x")
        code, err = self.run_it(sys.executable, "-c", f"open({inside!r}, 'w').close()")
        self.assertEqual(code, 0, err)  # the same write in the work checkout is allowed: the box is what refuses
        target = os.path.join(self.other, "x")
        code, err = self.run_it(sys.executable, "-c", f"open({target!r}, 'w').close()")
        self.assertNotEqual(code, 0, err)
        self.assertEqual(os.listdir(self.other), [])


if __name__ == "__main__":
    unittest.main()
