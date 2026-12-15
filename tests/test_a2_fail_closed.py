"""Tests that the gate's secret check and the optional git hooks fail closed when what they need is missing."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

POSIX_HOOK = unittest.skipIf(os.name == "nt", "the hook is a POSIX sh script and this test builds a POSIX-only PATH "
                                                "(/bin/sh, symlinked tools); git for Windows runs it under its own sh")


class SecretCheckOverARange(RepoCase):
    """A2-12: a range git cannot list is not read as 'no secret file was added'."""

    def test_a_range_git_cannot_list_cannot_be_checked(self):
        with self.assertRaises(loop_gate.CannotCheck):
            loop_gate.rule_no_secret_files(self.repo, "0" * 40, "HEAD")

    def test_a_readable_range_is_still_judged(self):
        write(self.repo, ".env", "X=1\n")
        self.commit("env")
        self.assertTrue(loop_gate.rule_no_secret_files(self.repo, self.base, "HEAD"))
        self.assertEqual(loop_gate.rule_no_secret_files(self.repo, "HEAD", "HEAD"), [])


@POSIX_HOOK
class GitHookScript(RepoCase):
    """A2-14: the optional git hook refuses on a loop or project branch when no python is on PATH; elsewhere it passes.

    A missing gate file still passes on every branch: test_a_missing_gate_file_does_not_block_a_commit keeps that.
    """

    def run_hook(self, gate, path):
        """Write the pre-commit hook text with gate as the gate's path and run it with PATH; return its exit code."""
        text = loop_gate.hook_text("pre-commit").replace(f"GATE={__import__('shlex').quote(os.path.abspath(loop_gate.__file__))}",
                                                         f"GATE={gate}")
        with tempfile.TemporaryDirectory() as folder:
            hook = os.path.join(folder, "pre-commit")
            write(folder, "pre-commit", text)
            os.chmod(hook, 0o755)
            done = subprocess.run(["/bin/sh", hook], cwd=self.repo, capture_output=True, text=True, check=False,
                                  env={"PATH": path, "HOME": os.environ.get("HOME", "")})
            return done.returncode, done.stderr

    def test_no_python_refuses_on_a_loop_branch_only(self):
        sh_only = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, sh_only)
        git = shutil.which("git")
        os.symlink(git, os.path.join(sh_only, "git"))
        for branch, expected in (("loop/001-x", 1), ("main", 0)):
            self.git("checkout", "-q", "-B", branch)
            self.assertEqual(self.run_hook("/nonexistent/loop_gate.py", os.environ["PATH"])[0], expected, branch)
            self.assertEqual(self.run_hook(os.path.abspath(loop_gate.__file__), sh_only)[0], expected, branch)

    def test_no_python_refuses_on_a_project_branch(self):
        """W2-30 Part 3b: with no python, a project/ branch is refused as a loop branch is; a missing gate refuses there too."""
        sh_only = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, sh_only)
        os.symlink(shutil.which("git"), os.path.join(sh_only, "git"))
        self.git("checkout", "-q", "-B", "project/csv-export")
        self.assertEqual(self.run_hook("/nonexistent/loop_gate.py", os.environ["PATH"])[0], 1)
        self.assertEqual(self.run_hook(os.path.abspath(loop_gate.__file__), sh_only)[0], 1)


if __name__ == "__main__":
    unittest.main()
