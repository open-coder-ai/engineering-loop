"""ci.yml runs the Windows job only when started by hand, with full history, and gives the suite time to finish."""
import os
import re
import unittest

from test_workflows import ROOT, read, strip_comments

CI = os.path.join(ROOT, ".github", "workflows", "ci.yml")
# The longest full-suite time recorded: 2430 s for 2174 tests on a 4-CPU Linux machine (pull request 116: 1890 s).
MEASURED_SUITE_SECONDS = 2430
# Windows: the slowest timed hosted run, 2505 tests in 17243 s (windows-2025, job 142504177237).
WINDOWS_TESTS, WINDOWS_SECONDS = 2505, 17243
TESTS = os.path.dirname(os.path.abspath(__file__))


def job(name):
    """Return the text of one job of ci.yml, comments removed."""
    text = strip_comments(read(CI))
    start = text.index(f"\n  {name}:\n")
    following = re.search(r"(?m)^  [\w-]+:\s*$", text[start + 2:])
    return text[start:start + 2 + following.start()] if following else text[start:]


class WindowsJobRuns(unittest.TestCase):
    """Owner decision 2026-12-01: the Windows job runs only when started by hand; Linux on every pull request."""

    def test_the_windows_jobs_only_trigger_is_workflow_dispatch(self):
        windows = job("script-tests-windows")
        self.assertEqual(re.findall(r"(?m)^    if: (.*)$", windows), ["github.event_name == 'workflow_dispatch'"])
        self.assertNotIn("needs:", windows)
        self.assertNotIn("\n  changes:\n", strip_comments(read(CI)))

    def test_the_linux_jobs_run_on_every_pull_request_and_push_to_main(self):
        text = strip_comments(read(CI))
        self.assertRegex(text, r"(?m)^  pull_request:\s*$")
        self.assertRegex(text, r"(?m)^  push:\n    branches: \[main\]$")
        for name in ("script-tests", "plugin-validate"):
            self.assertNotIn("if:", job(name), name)


class JobSettings(unittest.TestCase):
    """Full history on Windows as on Linux, and a suite timeout above the measured suite time."""

    def test_the_windows_job_checks_out_full_history(self):
        self.assertIn("fetch-depth: 0", job("script-tests-windows"))

    def test_the_linux_suite_timeout_is_above_the_measured_suite_time(self):
        minutes = int(re.search(r"timeout-minutes:\s*(\d+)", job("script-tests")).group(1))
        self.assertGreater(minutes * 60, MEASURED_SUITE_SECONDS)

    def test_the_windows_suite_timeout_is_above_the_measured_rate_times_the_suite(self):
        minutes = int(re.search(r"timeout-minutes:\s*(\d+)", job("script-tests-windows")).group(1))
        count = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS).countTestCases()
        self.assertGreater(minutes * 60, count * WINDOWS_SECONDS / WINDOWS_TESTS)
        self.assertLessEqual(minutes, 360, "GitHub ends a hosted job at 360 minutes")


if __name__ == "__main__":
    unittest.main()
