"""ci.yml runs the Windows job where it is needed, with full history, and gives the suite time to finish."""
import os
import re
import subprocess
import tempfile
import unittest

from test_workflows import ROOT, read, strip_comments

CI = os.path.join(ROOT, ".github", "workflows", "ci.yml")
# The longest full-suite time recorded: 2430 s for 2174 tests on a 4-CPU Linux machine (pull request 116: 1890 s).
MEASURED_SUITE_SECONDS = 2430
# Windows: about 530 tests in 50 minutes, as Carbon's outside confirmation review reported it, not a timed hosted
# run. Unverified until a hosted Windows run is timed; then replace these with that run's numbers.
WINDOWS_TESTS, WINDOWS_SECONDS = 530, 3000
TESTS = os.path.dirname(os.path.abspath(__file__))


def job(name):
    """Return the text of one job of ci.yml, comments removed."""
    text = strip_comments(read(CI))
    start = text.index(f"\n  {name}:\n")
    following = re.search(r"(?m)^  [\w-]+:\s*$", text[start + 2:])
    return text[start:start + 2 + following.start()] if following else text[start:]


def windows_decision(event, changed):
    """Run the changes job's shell step for an event and a changed-file list; return what it decides."""
    step = job("changes")
    script = step[step.index("run: |") + len("run: |"):]
    script = "\n".join(line[10:] for line in script.splitlines())
    script = script.replace('git diff --name-only "$BASE...$HEAD"', "printf '%s\\n' \"$CHANGED\"")
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "output")
        subprocess.run(["bash", "-c", script], check=True, env={**os.environ, "EVENT": event, "INPUT": "false",
                                                                 "CHANGED": changed, "GITHUB_OUTPUT": out})
        with open(out, encoding="utf-8") as handle:
            return handle.read().strip()


@unittest.skipIf(os.name == "nt", "runs the job's bash step, which needs a POSIX bash")
class WindowsJobRuns(unittest.TestCase):
    """The Windows job runs on a push to main and on a pull request that changes code the suite covers."""

    def test_a_push_to_main_runs_it(self):
        self.assertEqual(windows_decision("push", "README.md"), "windows=true")

    def test_a_pull_request_changing_tools_or_guardrails_runs_it(self):
        for path in ("tools/build_packaging.py", "guardrails/setup_guardrails.py",
                     "plugins/engineering-loop/scripts/loop_gate.py", "tests/helpers.py"):
            with self.subTest(path=path):
                self.assertEqual(windows_decision("pull_request", path), "windows=true")

    def test_a_docs_only_pull_request_does_not(self):
        self.assertEqual(windows_decision("pull_request", "docs/roadmap.md"), "windows=false")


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
