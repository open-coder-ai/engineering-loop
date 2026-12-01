"""ci.yml runs the Windows job only where the owner chose, with full history, and gives the suite time to finish."""
import os
import re
import subprocess
import tempfile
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


def windows_decision(event, ref="", head_ref=""):
    """Run the changes job's shell step for an event, its ref and a pull request's head branch; return its output."""
    step = job("changes")
    script = step[step.index("run: |") + len("run: |"):]
    script = "\n".join(line[10:] for line in script.splitlines())
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "output")
        subprocess.run(["bash", "-c", script], check=True, env={**os.environ, "EVENT": event, "REF": ref,
                                                                 "HEAD_REF": head_ref, "GITHUB_OUTPUT": out})
        with open(out, encoding="utf-8") as handle:
            return handle.read().strip()


@unittest.skipIf(os.name == "nt", "runs the job's bash step, which needs a POSIX bash")
class WindowsJobRuns(unittest.TestCase):
    """Owner decision 2026-12-01: Windows runs on a push to main, a pull request from windows-ci-green and a run
    started by hand, and on nothing else; Linux runs on every pull request."""

    def test_exactly_a_push_to_main_a_windows_ci_green_pull_request_and_a_dispatch_run_it(self):
        cases = {("push", "refs/heads/main", ""): True, ("workflow_dispatch", "refs/heads/main", ""): True,
                 ("workflow_dispatch", "refs/heads/other", ""): True,
                 ("pull_request", "refs/pull/131/merge", "windows-ci-green"): True,
                 ("pull_request", "refs/pull/132/merge", "g2-spec-lock"): False,
                 ("pull_request", "refs/pull/133/merge", "windows-ci-green-2"): False,
                 ("pull_request", "refs/pull/134/merge", "main"): False,
                 ("push", "refs/heads/windows-ci-green", ""): False, ("push", "refs/tags/v1", ""): False,
                 ("pull_request_target", "refs/heads/main", "windows-ci-green"): False, ("schedule", "", ""): False}
        for (event, ref, head), runs in cases.items():
            with self.subTest(event=event, ref=ref, head=head):
                self.assertEqual(windows_decision(event, ref, head), f"windows={str(runs).lower()}")

    def test_the_windows_job_runs_only_on_that_decision_and_linux_on_every_pull_request(self):
        windows, linux = job("script-tests-windows"), job("script-tests")
        self.assertIn("needs: changes", windows)
        self.assertIn("if: needs.changes.outputs.windows == 'true'", windows)
        self.assertNotIn("if:", linux)
        self.assertRegex(read(CI), r"(?m)^  pull_request:\s*$")

    def test_a_newer_push_cancels_the_older_run_on_the_same_branch(self):
        text = strip_comments(read(CI))
        self.assertIn("group: ci-${{ github.ref }}", text)
        self.assertIn("cancel-in-progress: true", text)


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
