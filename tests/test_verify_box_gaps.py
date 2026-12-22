"""Tests that the verify box removes credentials from the command's environment and refuses a too-wide --checkout."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import verify_box  # noqa: E402
import verify_box_env  # noqa: E402

BOX = os.path.join(SCRIPTS, "verify_box.py")
READY, WHY = verify_box.available()
NAMES = ("GH_TOKEN", "GITHUB_TOKEN", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "CLOUDSDK_AUTH_ACCESS_TOKEN",
         "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_SESSION_INGRESS_TOKEN_FILE", "PROBE_FAKE_TOKEN", "MY_API_KEY_2",
         "SOME_ACCESS_KEY_ID", "DB_SECRET_NAME", "Github_Credentials")
VALUE = "value-that-must-not-leak"
UNAVAILABLE = ("import sys; sys.path.insert(0, " + repr(SCRIPTS) + "); import verify_box; "
               "verify_box.available = lambda: (False, 'stubbed'); sys.exit(verify_box.main(sys.argv[1:]))")
LIST_SECRETS = ("import os; print(','.join(sorted(n for n in os.environ if any(w in n.upper() for w in "
                "('TOKEN','SECRET','KEY','CREDENTIAL','AWS_','CLOUDSDK_')))))")


def run(args, cwd=None, env=None):
    """Run the launcher with args; return the finished process."""
    return subprocess.run([sys.executable, BOX, *args], capture_output=True, text=True, cwd=cwd, env=env,
                          encoding="utf-8", errors="replace", timeout=120, check=False)


def git(folder, *args):
    """Run git in folder."""
    subprocess.run(["git", "-C", folder, *args], capture_output=True, check=True)


class Environment(unittest.TestCase):
    """The boxed command sees no credential-bearing name; the line says how many went."""

    def setUp(self):
        self.env = dict(os.environ, **{name: VALUE for name in NAMES})

    @unittest.skipUnless(READY, f"the verify box is not available here: {WHY}")
    def test_no_credential_name_is_visible_in_the_box_and_all_are_visible_without_it(self):
        with tempfile.TemporaryDirectory() as folder:
            boxed = run(["--checkout", folder, "--", sys.executable, "-c", LIST_SECRETS], cwd=folder, env=self.env)
        plain = subprocess.run([sys.executable, "-c", LIST_SECRETS], capture_output=True, text=True, env=self.env,
                               check=False)
        self.assertEqual(boxed.returncode, 0, boxed.stderr)
        for name in NAMES:
            self.assertIn(name, plain.stdout.strip().split(","))
            self.assertNotIn(name, boxed.stdout.strip().split(","))
        self.assertNotIn(VALUE, boxed.stdout + boxed.stderr)

    @unittest.skipUnless(READY, f"the verify box is not available here: {WHY}")
    def test_the_line_gives_the_count_and_never_a_name_or_a_value(self):
        with tempfile.TemporaryDirectory() as folder:
            done = run(["--checkout", folder, "--", sys.executable, "-c", "pass"], cwd=folder, env=self.env)
        count = len(verify_box_env.credential_names(self.env, verify_box.load_policy()))
        self.assertGreaterEqual(count, len(NAMES))
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
        self.assertTrue(done.stderr.strip().endswith("; " + verify_box_env.status(count)), done.stderr)
        for name in NAMES:
            self.assertNotIn(name, done.stderr)

    @unittest.skipUnless(READY, f"the verify box is not available here: {WHY}")
    def test_ordinary_names_stay(self):
        with tempfile.TemporaryDirectory() as folder:
            done = run(["--checkout", folder, "--", sys.executable, "-c",
                        "import os; print(os.environ['PATH'] != '', os.environ['KEEP_ME'])"], cwd=folder,
                       env=dict(self.env, KEEP_ME="kept"))
        self.assertEqual(done.stdout.strip(), "True kept")

    def test_the_policy_lists_names_and_patterns(self):
        policy = verify_box.load_policy()
        self.assertEqual(sorted(policy["env_names"]), ["GH_TOKEN", "GITHUB_TOKEN"])
        for pattern in ("AWS_*", "CLOUDSDK_*", "*_TOKEN", "*_SECRET*", "*_API_KEY*", "*_ACCESS_KEY*"):
            self.assertIn(pattern, policy["env_patterns"])

    def test_scrub_removes_by_name_pattern_and_word_only(self):
        environ = {"GH_TOKEN": "a", "AWS_REGION": "b", "X_SECRET_Y": "c", "my_token": "d", "PATH": "/bin",
                   "HOME": "/h", "TMPDIR": "/t"}
        self.assertEqual(verify_box_env.scrub(environ, verify_box.load_policy()), 4)
        self.assertEqual(sorted(environ), ["HOME", "PATH", "TMPDIR"])

    def test_a_secret_word_counts_only_as_a_whole_part_of_the_name(self):
        policy = verify_box.load_policy()
        for name, removed in (("TOKENIZERS_PARALLELISM", False), ("MY_TOKEN", True), ("NPM_TOKENS", True),
                              ("GIT_CREDENTIALS", True), ("APP_SECRET", True), ("SECRETARY_NAME", False),
                              ("my-secret-thing", True), ("Github_Credentials", True)):
            with self.subTest(name=name):
                self.assertEqual(verify_box_env.credential_names({name: "x"}, policy), [name] if removed else [])

    def test_on_windows_the_command_runs_with_its_words_whole_and_its_exit_status_comes_back(self):
        """os.execvp there starts a new process, ends this one at once and does not quote: a word with a space was cut."""
        words = [sys.executable, "-c", "import os; print(1)"]
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(verify_box, "enter", return_value=[]), \
                mock.patch.object(verify_box.os, "name", "nt"), \
                mock.patch.object(verify_box.subprocess, "run", return_value=mock.Mock(returncode=7)) as ran, \
                mock.patch.object(verify_box.os, "execvp") as replaced:
            code = verify_box.main(["--checkout", folder, "--", *words])
        self.assertEqual((code, ran.call_args.args[0]), (7, words))
        replaced.assert_not_called()

    def test_without_the_box_nothing_is_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, "-c", UNAVAILABLE, "--checkout", folder, "--", sys.executable, "-c",
                                   "import os; print(os.environ['GH_TOKEN'])"], capture_output=True, text=True,
                                  cwd=folder, env=self.env, check=False)
        self.assertEqual(done.stdout.strip(), VALUE, done.stderr)
        self.assertIn("not available", done.stderr)
        self.assertNotIn("credential-bearing", done.stderr)


class Checkout(unittest.TestCase):
    """A --checkout far wider than a checkout is refused with exit 2 before anything runs."""

    def setUp(self):
        self.base = tempfile.TemporaryDirectory()
        self.addCleanup(self.base.cleanup)
        self.repo = os.path.realpath(os.path.join(self.base.name, "repo"))
        os.makedirs(os.path.join(self.repo, "sub"))
        git(self.repo, "init", "-q")
        self.marker = os.path.join(self.repo, "sub", "ran")
        self.command = ["--", sys.executable, "-c", f"open({self.marker!r}, 'w').close()"]

    def refused(self, checkout, cwd=None):
        done = run(["--checkout", checkout, *self.command], cwd=cwd or self.repo)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertFalse(os.path.exists(self.marker), "the command ran")
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
        return done.stderr

    def test_a_home_folder_inside_a_folder_the_box_grants_refuses_the_command_and_a_normal_home_runs_it(self):
        if not verify_box.available()[0]:
            self.skipTest("the box is not available here, so there is nothing it could refuse")
        granted = os.path.join(os.path.realpath("/usr"), "share", "verify-box-test-home")  # /usr is granted to read
        done = run(["--checkout", self.repo, *self.command], cwd=self.repo, env={**os.environ, "HOME": granted})
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertFalse(os.path.exists(self.marker), "the command ran without the box")
        self.assertIn("cannot keep it out", done.stderr)
        done = run(["--checkout", self.repo, *self.command], cwd=self.repo)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.exists(self.marker), "the command did not run in the box")

    def test_the_root_folder(self):
        self.assertIn("root folder", self.refused(os.sep))

    def test_the_home_folder(self):
        self.assertIn("home folder", self.refused(os.path.expanduser("~")))

    def test_a_folder_holding_the_home_folder(self):
        above = os.path.dirname(os.path.realpath(os.path.expanduser("~")))
        self.assertRegex(self.refused(above), "home folder|root folder|temp folder")

    def test_the_system_temp_folder_itself(self):
        self.assertIn("temp folder", self.refused(tempfile.gettempdir()))

    def test_the_parent_of_the_worktree(self):
        self.assertIn("above the git worktree", self.refused(self.base.name))

    def test_the_parent_when_the_current_folder_is_a_subfolder(self):
        self.refused(os.path.dirname(self.repo), cwd=os.path.join(self.repo, "sub"))

    @unittest.skipUnless(READY, f"the verify box is not available here: {WHY}")
    def test_the_worktree_and_a_subfolder_of_it_stay_allowed(self):
        for checkout in (self.repo, os.path.join(self.repo, "sub")):
            done = run(["--checkout", checkout, *self.command], cwd=os.path.join(self.repo, "sub"))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(os.path.exists(self.marker))
            os.remove(self.marker)

    def test_a_folder_below_the_temp_folder_is_not_refused(self):
        self.assertEqual(verify_box_env.checkout_refusal(self.repo, cwd=self.repo), "")

    def test_a_missing_landlock_keeps_the_not_available_line_for_a_good_checkout(self):
        done = subprocess.run([sys.executable, "-c", UNAVAILABLE, "--checkout", self.repo, *self.command],
                              capture_output=True, text=True, cwd=self.repo, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("not available (stubbed)", done.stderr)


if __name__ == "__main__":
    unittest.main()
