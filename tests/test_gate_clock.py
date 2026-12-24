"""GATE-CLOCK: a judging that fails skips none of the cheap checks."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_gate_trial_refusals import refusal_of

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_gitrepo  # noqa: E402
import loop_gate_hook  # noqa: E402

PUSH = "git push --force origin HEAD"


def repo_on(case, branch):
    """Return a new repo the loop has no link for, on this branch, removed with the test."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    repo = os.path.realpath(folder.name)
    subprocess.run(["git", "init", "-q", repo], check=True)
    subprocess.run(["git", "-C", repo, "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
    return repo


def at_once(command, repo):
    """Fail as a judging that ran out of time does, without spending any."""
    raise gate_base.OutOfTime("the hook's time is used up")


def all_spent(command, repo):
    """Fail as a judging that used the hook's whole time does."""
    gate_base.CLOCK.update(deadline=time.monotonic() - 1, expired=True)
    gate_base.loop_paths.DEADLINE[:] = [gate_base.CLOCK["deadline"]]
    raise gate_base.OutOfTime("the hook's time is used up")


class AfterAFailedJudging(unittest.TestCase):
    """The failure is a pass where the loop does not judge; the checks after it are still asked."""

    def said(self, command, repo, judging):
        """Return the hook's refusal for a command whose judging fails this way."""
        with mock.patch.object(loop_gate_hook, "judged", judging):
            return refusal_of(command, repo)[0]

    def test_a_push_on_an_unlinked_loop_branch_is_refused(self):
        repo = repo_on(self, "loop/001-x")
        for judging in (at_once, all_spent):
            with self.subTest(judging=judging.__name__):
                self.assertIn("a branch only the loop makes", self.said(PUSH, repo, judging))

    def test_another_branch_and_a_command_without_git_pass(self):
        for branch, command in (("main", PUSH), ("feature/x", PUSH), ("loop/001-x", "ls -l")):
            repo = repo_on(self, branch)
            for judging in (at_once, all_spent):
                with self.subTest(branch=branch, command=command, judging=judging.__name__):
                    self.assertEqual(self.said(command, repo, judging), "")

    def test_a_command_acting_in_a_judged_folder_is_still_refused_as_unchecked(self):
        here, there = repo_on(self, "main"), repo_on(self, "main")
        with mock.patch.object(gate_gitrepo, "watching", lambda folder: os.path.realpath(folder) == there):
            self.assertIn("could not finish checking", self.said(f"cd {there} && ls", here, all_spent))

    def test_the_persons_step_is_still_asked_with_time_of_its_own(self):
        left = []

        def step(payload, command, repo):
            left.append(gate_base.CLOCK["deadline"] - time.monotonic())
            return "Engineering loop: refused. asked"

        with mock.patch.object(loop_gate_hook, "person_step_answer", step):
            self.assertIn("asked", self.said("python3 x.py", repo_on(self, "main"), all_spent))
        self.assertGreater(left[0], 1)

    def test_no_bootstrap_prompt_follows_a_failed_judging(self):
        with mock.patch.object(loop_gate_hook, "bootstrap_answer") as asked, \
                mock.patch.object(loop_gate_hook.gate_bootstrap, "candidate", return_value={"top": "x"}):
            self.assertEqual(self.said("git push origin main", repo_on(self, "main"), at_once), "")
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
