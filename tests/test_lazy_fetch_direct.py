"""W2-44c: the plain direct git calls never lazy-fetch, so a repo's own config runs no command."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_lazy_fetch_paths import VARIANTS, variant
from test_loop_md_no_lazy_fetch import hostile, plain_env

sys.path.insert(0, SCRIPTS)
import check_tests_locked
import dry_run
import dry_run_agent
import loop_paths
import project_guard
import project_run
import project_verify
import select_checks
import verify_record


def via_project_run(work, missing):
    """Run project_run.run_git on the missing commit."""
    project_run.run_git(work, "log", "-1", missing)
    project_run.run_git(work, "rev-parse", "--verify", f"{missing}^{{commit}}")


def via_project_verify(work, missing):
    """Run project_verify.run_git and git_out on the missing commit."""
    project_verify.run_git(work, "log", "-1", missing)
    project_verify.git_out(work, "show", f"{missing}:a/f0.txt")


def via_verify_record(work, missing):
    """Run verify_record.head, in_repo and tracked on the missing commit."""
    with contextlib.suppress(verify_record.CannotCheck):
        verify_record.head(work, missing)
    verify_record.in_repo(work)
    verify_record.tracked(work, missing)


def via_check_tests_locked(work, missing):
    """Run check_tests_locked's direct git calls (git_run, mode_and_blob_at, digest_at, the History reads)."""
    check_tests_locked.git_run(work, ["log", "-1", missing])
    check_tests_locked.mode_and_blob_at(work, missing, "a/f0.txt")
    check_tests_locked.digest_at(work, missing, "a/f0.txt")
    check_tests_locked.git_run(work, ["cat-file", "--batch"], input=(missing + "\n").encode())
    check_tests_locked.git_run(work, ["cat-file", "--batch-check"], input=(missing + "\n").encode())
    check_tests_locked.git_run(work, ["log", "--full-history", "-m", "--raw", missing, "--"])


def via_dry_run(work, missing):
    """Run dry_run.git, probe and is_ancestor on the missing commit."""
    with contextlib.suppress(dry_run.Stop):
        dry_run.git(work, "log", "-1", missing)
    dry_run.probe(work, "show", "-s", "--format=%T", missing)
    dry_run.is_ancestor(work, missing, "HEAD")


def via_dry_run_agent(work, missing):
    """Run dry_run_agent.reflog (a reflog read) in the clone."""
    dry_run_agent.reflog(work, "main")
    loop_paths.run_in(work, ["log", "-g", "--format=%H", missing, "--"], capture_output=True, check=False)


def via_project_guard(work, missing):
    """Run project_guard.committed_outside on a path at HEAD and on a path the missing commit names."""
    project_guard.committed_outside(work, os.path.join(work, "a", "f0.txt"))
    loop_paths.run_in(work, ["show", f"{missing}:a/f0.txt"], capture_output=True, check=False)


def via_select_checks(work, missing):
    """Run select_checks.diff_text between the missing commit and HEAD."""
    with contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
        select_checks.diff_text(work, missing, "HEAD", [])


FUNCTIONS = {"project_run.run_git": via_project_run, "project_verify.run_git/git_out": via_project_verify,
             "verify_record.head/in_repo/tracked": via_verify_record,
             "check_tests_locked.git_run/mode_and_blob_at/digest_at": via_check_tests_locked,
             "dry_run.git/probe/is_ancestor": via_dry_run, "dry_run_agent.reflog": via_dry_run_agent,
             "project_guard.committed_outside": via_project_guard, "select_checks.diff_text": via_select_checks}


@unittest.skipIf(os.name == "nt", "the S and P stand-ins are shell scripts")
class Direct(unittest.TestCase):
    """A direct git call naming a missing object does not fetch it, in each way a config runs a command."""

    def build(self, kind):
        """Build the hostile clone for one variant; return (clone, missing commit, marker, environment)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        work, missing, _ = hostile(root)
        marker, bin_folder = variant(root, work, kind)
        env = plain_env()
        if bin_folder:
            env["PATH"] = bin_folder + os.pathsep + env["PATH"]
        return work, missing, marker, env

    def test_the_fixture_runs_the_command_on_a_plain_git_read(self):
        for kind in VARIANTS:
            with self.subTest(variant=kind):
                work, missing, marker, env = self.build(kind)
                subprocess.run(["git", "-C", work, "log", "-1", missing], capture_output=True, check=False, env=env)
                self.assertTrue(os.path.exists(marker), "the fixture must show the defect a plain read has")

    def test_no_listed_function_runs_the_command(self):
        for kind in VARIANTS:
            for name, call in FUNCTIONS.items():
                with self.subTest(variant=kind, function=name):
                    work, missing, marker, env = self.build(kind)
                    with mock.patch.dict(os.environ, env, clear=True):
                        call(work, missing)
                    self.assertFalse(os.path.exists(marker), f"{name} ran the repo's command")


if __name__ == "__main__":
    unittest.main()
