"""Tests that check_author.py trusts only admin or write, validates its inputs and never goes through a shell."""
import os
import subprocess
import tempfile
import unittest

from helpers import run_script, stand_in

FAKE = """#!{python}
import os, sys
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if os.environ.get("FAKE_GH_ERR"):
    sys.stderr.write(os.environ["FAKE_GH_ERR"])
    sys.exit(int(os.environ.get("FAKE_GH_EXIT", "1")))
print(os.environ.get("FAKE_GH_OUT", ""))
"""


class CheckAuthor(unittest.TestCase):
    """Run the script with a stand-in gh first on PATH."""

    def setUp(self):
        """Make a stand-in gh and its log."""
        self.folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, ignore_errors=True))
        stand_in(self.folder, "gh", FAKE)
        self.log = os.path.join(self.folder, "log")

    def run_check(self, repo, login, **env):
        """Return (code, stdout, stderr) with the stand-in on PATH."""
        env = {"PATH": self.folder + os.pathsep + os.environ["PATH"], "FAKE_GH_LOG": self.log, **env}
        return run_script("check_author.py", repo, login, env=env)

    def calls(self):
        """Return the argument lines the stand-in gh saw."""
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def test_admin_and_write_are_trusted_and_the_call_is_the_rest_permission_endpoint(self):
        for level in ("admin", "write"):
            with self.subTest(level=level):
                code, out, err = self.run_check("acme/app", "dana-ops", FAKE_GH_OUT=level)
                self.assertEqual(code, 0, err)
                self.assertIn(f"trusted: dana-ops has {level}", out)
        self.assertEqual(self.calls()[-1], "api repos/acme/app/collaborators/dana-ops/permission --jq .permission")

    def test_read_none_triage_and_odd_answers_are_not_trusted(self):
        for answer in ("read", "none", "triage", "maintain", "", "Write", "write admin", "writer"):
            with self.subTest(answer=answer):
                code, _, err = self.run_check("acme/app", "dana", FAKE_GH_OUT=answer)
                self.assertEqual(code, 1, err)
                self.assertIn("not trusted", err)

    def test_an_error_or_a_404_is_not_trusted(self):
        code, _, err = self.run_check("acme/app", "dana", FAKE_GH_ERR="gh: Not Found (HTTP 404)", FAKE_GH_EXIT="1")
        self.assertEqual(code, 1, err)
        self.assertIn("Not Found", err)

    def test_a_missing_gh_is_not_trusted(self):
        code, _, err = run_script("check_author.py", "acme/app", "dana", env={"PATH": self.folder + "-none"})
        self.assertEqual(code, 1, err)
        self.assertIn("could not run gh", err)

    def test_invalid_logins_are_refused_before_gh_runs(self):
        for login in ("dana[bot]", "dana;rm", "dana/../x", "a b", "$(id)", "x" * 40, "", "dana\nx", "dä"):
            with self.subTest(login=login):
                code, _, err = self.run_check("acme/app", login, FAKE_GH_OUT="admin")
                self.assertEqual(code, 1, err)
                self.assertIn("not a valid user login", err)
        self.assertEqual(self.calls(), [])

    def test_a_login_that_looks_like_an_option_is_not_trusted(self):
        code, _, err = self.run_check("acme/app", "-dana", FAKE_GH_OUT="admin")
        self.assertNotEqual(code, 0, err)
        self.assertEqual(self.calls(), [])

    def test_a_39_character_login_is_accepted(self):
        code, _, err = self.run_check("acme/app", "a" * 39, FAKE_GH_OUT="write")
        self.assertEqual(code, 0, err)

    def test_invalid_repos_are_refused_before_gh_runs(self):
        for repo in ("acme", "acme/app/extra", "../app", "acme/..", "acme/ap p", "a;b/c", "/app", "acme/"):
            with self.subTest(repo=repo):
                code, _, err = self.run_check(repo, "dana", FAKE_GH_OUT="admin")
                self.assertEqual(code, 1, err)
                self.assertIn("not an owner/repo name", err)
        self.assertEqual(self.calls(), [])

    def test_the_script_uses_a_list_argv_and_no_shell(self):
        with open(os.path.join(os.path.dirname(__import__("helpers").SCRIPTS), "scripts", "check_author.py"),
                  encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("shell=False", source)
        self.assertNotIn("shell=True", source)
        self.assertNotIn("os.system", source)
        self.assertNotIn("graphql", source.lower())


class NoGh(unittest.TestCase):
    """B1: git without GitHub. A missing gh is named, and nothing is trusted that was not checked."""

    def setUp(self):
        """Make a local git repo with no remote and a stand-in gh in a folder that is not on PATH."""
        self.folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, ignore_errors=True))
        self.repo = os.path.join(self.folder, "local")
        os.makedirs(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q", "-b", "main"], check=True, capture_output=True)
        self.gh_dir = os.path.join(self.folder, "bin")
        os.makedirs(self.gh_dir)
        stand_in(self.gh_dir, "gh", FAKE)
        self.log = os.path.join(self.folder, "log")

    def test_no_gh_and_no_remote_is_refused_and_the_message_says_nothing_was_checked(self):
        code, out, err = run_script("check_author.py", "acme/app", "dana", cwd=self.repo,
                                    env={"PATH": os.path.join(self.folder, "empty")})
        self.assertEqual((code, out), (1, ""))
        self.assertIn("could not run gh", err)
        self.assertIn("was not checked", err)
        self.assertIn("dana on acme/app", err)

    def test_with_gh_present_no_refusal_is_relaxed_and_no_message_blames_a_missing_gh(self):
        env = {"PATH": self.gh_dir + os.pathsep + os.environ["PATH"], "FAKE_GH_LOG": self.log}
        for answer, wanted in (("admin", 0), ("write", 0), ("read", 1), ("none", 1), ("triage", 1), ("", 1)):
            with self.subTest(answer=answer):
                code, _, err = run_script("check_author.py", "acme/app", "dana", cwd=self.repo,
                                          env={**env, "FAKE_GH_OUT": answer})
                self.assertEqual(code, wanted)
                self.assertNotIn("was not checked", err)
        code, _, err = run_script("check_author.py", "acme/app", "dana", cwd=self.repo,
                                  env={**env, "FAKE_GH_ERR": "gh: Not Found (HTTP 404)"})
        self.assertEqual(code, 1)
        self.assertNotIn("was not checked", err)


if __name__ == "__main__":
    unittest.main()
