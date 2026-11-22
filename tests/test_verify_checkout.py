"""verify_checkout.py: the verifier runs in a fresh checkout of the stamped commit, and nothing else leaks in."""
import os
import shutil
import subprocess
import sys
import unittest

from helpers import RepoCase, run_script, write

HEAD = "import unittest\n\nimport {}\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assert"
FAILING = HEAD.format("mod") + "Equal(mod.value(), 2)\n"
PASSING = FAILING.replace("2)", "1)")
HELPER_TEST = HEAD.format("helper") + "True(helper.OK)\n"


def snapshot(repo):
    """Return every file outside .git with its bytes, plus what git says is staged and changed."""
    files = {}
    for folder, names, found in os.walk(repo):
        names[:] = [name for name in names if name != ".git"]
        for name in found:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                files[os.path.relpath(path, repo)] = handle.read()
    git = [subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True).stdout
           for args in (("status", "--porcelain=v2", "--untracked-files=all"), ("diff", "--cached"), ("diff",))]
    return files, git


class VerifyCheckout(RepoCase):
    """Real temporary repositories, real clones."""

    def setUp(self):
        """A repository whose test fails at its commit."""
        super().setUp()
        write(self.repo, "mod.py", "def value():\n    return 1\n")
        write(self.repo, "test_mod.py", FAILING)
        self.head = self.commit("failing")

    def prepare(self, *args):
        """Run prepare on the repository; return (code, checkout folder or None, stdout, stderr)."""
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, *args)
        folder = next((line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: ")), None)
        if folder:
            self.addCleanup(shutil.rmtree, folder, True)
        return code, folder, out, err

    def unittest_in(self, folder):
        """Run python -m unittest in a folder and return the exit code."""
        return subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=folder, capture_output=True).returncode

    def test_clean_commit_prepares_runs_stays_unchanged_and_is_removed(self):
        write(self.repo, "test_mod.py", PASSING)
        head = self.commit("passing")
        code, folder, out, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertIn(f"commit: {head}", out)
        self.assertEqual(len(head), 40)
        self.assertFalse(folder.startswith(self.repo))
        self.assertEqual(self.git("rev-parse", "HEAD", repo=folder), head)
        with open(os.path.join(folder, ".git", "engineering-loop-verify-checkout"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), head)
        self.assertEqual(self.unittest_in(folder), 0)
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)
        self.assertFalse(os.path.exists(folder))

    def test_a_fix_that_exists_only_in_the_original_checkout_is_absent_from_the_prepared_one(self):
        for name in ("unstaged", "staged"):
            with self.subTest(name):
                self.assertEqual(self.unittest_in(self.repo), 1)
                write(self.repo, "mod.py", "def value():\n    return 2  # fixed\n")
                if name == "staged":
                    self.git("add", "mod.py")
                self.assertEqual(self.unittest_in(self.repo), 0, "the fix makes the original checkout pass")
                code, folder, _, _ = self.prepare()
                self.assertEqual(code, 0)
                self.assertEqual(self.unittest_in(folder), 1)
                self.git("checkout", "-q", "HEAD", "--", "mod.py")

    def test_an_untracked_helper_present_only_in_the_original_checkout_is_absent(self):
        write(self.repo, "test_mod.py", HELPER_TEST)
        self.commit("needs a helper")
        write(self.repo, "helper.py", "OK = True\n")
        self.assertEqual(self.unittest_in(self.repo), 0)
        code, folder, _, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(folder, "helper.py")))
        self.assertEqual(self.unittest_in(folder), 1)

    def test_status_names_a_changed_tracked_file_and_an_unexpected_untracked_file(self):
        _, folder, _, _ = self.prepare()
        write(folder, "mod.py", "def value():\n    return 2\n")
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "mod.py" in out), (1, True))
        self.git("checkout", "-q", "--", "mod.py", repo=folder)
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)
        write(folder, "helper.py", "OK = True\n")
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "helper.py" in out), (1, True))

    def test_status_names_a_staged_change_and_a_moved_head(self):
        _, folder, _, _ = self.prepare()
        write(folder, "mod.py", "def value():\n    return 2\n")
        self.git("add", "mod.py", repo=folder)
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "mod.py" in out), (1, True))
        self.git("commit", "-q", "-m", "moved", repo=folder)
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "HEAD moved" in out), (1, True))

    def test_build_output_is_accepted(self):
        _, folder, _, _ = self.prepare()
        self.unittest_in(folder)
        write(folder, "pkg/__pycache__/x.cpython-313.pyc", "x")
        write(folder, ".pytest_cache/v/cache/lastfailed", "{}")
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)

    def test_the_original_checkout_is_byte_identical_after_prepare_a_failing_run_and_clean(self):
        write(self.repo, "mod.py", "def value():\n    return 2\n")
        self.git("add", "mod.py")
        write(self.repo, "staged_then_edited.py", "a = 1\n")
        self.git("add", "staged_then_edited.py")
        write(self.repo, "staged_then_edited.py", "a = 2\n")
        write(self.repo, "untracked.py", "u = 1\n")
        before = snapshot(self.repo)
        code, folder, _, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertEqual(self.unittest_in(folder), 1)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)
        self.assertEqual(snapshot(self.repo), before)

    def test_clean_refuses_a_folder_without_the_marker(self):
        code, _, err = run_script("verify_checkout.py", "clean", self.repo)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "mod.py")))

    def test_errors_exit_2_with_one_line(self):
        code, _, _, err = self.prepare("--commit", "0" * 40)
        self.assertEqual((code, len(err.strip().splitlines())), (2, 1))
        into = os.path.join(self.repo, "..", "dirty-into")
        write(into, "keep.txt", "x")
        self.addCleanup(shutil.rmtree, into, True)
        code, _, _, err = self.prepare("--into", into)
        self.assertEqual((code, len(err.strip().splitlines())), (2, 1))
        self.assertTrue(os.path.exists(os.path.join(into, "keep.txt")))
        code, _, _, err = self.prepare("--into", os.path.join(self.repo, "inside"))
        self.assertEqual(code, 2)
        missing = os.path.join(os.path.dirname(self.repo), "no-such-repo")
        code, _, err = run_script("verify_checkout.py", "prepare", "--repo", missing)
        self.assertEqual(code, 2)

    def test_into_an_empty_folder_and_an_older_commit(self):
        old = self.head
        write(self.repo, "test_mod.py", PASSING)
        self.commit("passing")
        into = os.path.join(self.repo, "..", "empty-into")
        os.makedirs(into)
        self.addCleanup(shutil.rmtree, into, True)
        code, folder, _, _ = self.prepare("--commit", old, "--into", into)
        self.assertEqual(code, 0)
        self.assertEqual(self.unittest_in(folder), 1)


if __name__ == "__main__":
    unittest.main()
