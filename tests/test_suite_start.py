"""A suite's first program is in its job before it runs: on Windows it starts suspended, joins, and is let run."""
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run_job  # noqa: E402
from loop_run_ended import SUSPENDED  # noqa: E402


class SuspendedStart(unittest.TestCase):
    """The order of start, join and resume, with Windows' calls stood in for."""

    def start(self, platform="win32", resumed=0, join=None):
        """Start a stand-in program; return (the calls in order, the process)."""
        order, process = [], mock.Mock(_handle=99)
        kernel = mock.Mock()
        kernel.NtResumeProcess.side_effect = lambda held: order.append(("resume", held.value)) or resumed

        def started(_argv, **kwargs):
            order.append(("start", kwargs.get("creationflags")))
            return process

        popen = mock.Mock(side_effect=started)
        with mock.patch.object(project_run_job.sys, "platform", platform), \
                mock.patch.object(project_run_job.ctypes, "WinDLL", create=True, return_value=kernel), \
                mock.patch.object(project_run_job.subprocess, "Popen", popen):
            try:
                project_run_job.start_in_job(["x"], join or (lambda child: order.append(("join", child is process))),
                                             **({"creationflags": 512} if platform == "win32" else {}))
            except OSError:
                order.append(("error", None))
        return order, process

    def test_it_starts_suspended_joins_and_then_runs(self):
        order, process = self.start()
        self.assertEqual(order, [("start", 512 | SUSPENDED), ("join", True), ("resume", 99)])
        process.kill.assert_not_called()

    def test_one_that_cannot_be_let_run_is_ended_and_said(self):
        order, process = self.start(resumed=1)
        self.assertEqual(order[-1], ("error", None))
        process.kill.assert_called_once()

    def test_a_join_that_breaks_leaves_nothing_suspended(self):
        order, process = self.start(join=mock.Mock(side_effect=OSError("no job")))
        self.assertEqual([name for name, _ in order], ["start", "error"])
        process.kill.assert_called_once()

    def test_elsewhere_the_start_is_as_it_was(self):
        order, _ = self.start(platform="linux")
        self.assertEqual(order, [("start", None), ("join", True)])


if __name__ == "__main__":
    unittest.main()
