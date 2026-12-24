"""Tests that the growth helpers read a clock fine enough to tell growth from timer grain."""
import subprocess
import time
import unittest

import helpers


class Clock(unittest.TestCase):
    """helpers.cpu_clock: process_time only where it really is fine-grained."""

    def test_windows_reads_the_wall_clock_although_it_reports_a_fine_process_time(self):
        self.assertIs(helpers.cpu_clock("nt", 1e-07), time.perf_counter)

    def test_a_coarse_reported_resolution_reads_the_wall_clock(self):
        self.assertIs(helpers.cpu_clock("posix", 0.015625), time.perf_counter)

    def test_a_fine_process_time_off_windows_is_cpu_time(self):
        self.assertIs(helpers.cpu_clock("posix", 1e-09), time.process_time)


class FailedGit(helpers.RepoCase):
    """A git that fails in any test says why."""

    def test_the_failure_shows_what_git_wrote(self):
        with self.assertRaises(subprocess.CalledProcessError) as failed:
            self.git("rev-parse", "--verify", "no-such-branch")
        self.assertIn("fatal: Needed a single revision", str(failed.exception))


if __name__ == "__main__":
    unittest.main()
