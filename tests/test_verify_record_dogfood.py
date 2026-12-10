"""S-B11: the verify-record dogfood job of ci.yml and the fixture pair it judges (a forged record and a genuine one)."""
import os
import re
import shutil
import subprocess
import unittest

from test_ci_jobs import job
from test_workflows import ROOT

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "verify_record_dogfood")
JUDGE = os.path.join(FIXTURES, "judge.sh")
EXAMPLE = os.path.join(ROOT, "docs", "examples", "verify-record.yml")
BASH = shutil.which("bash")
# The one line verify_record.py ci prints for the genuine fixture (S-B13 added the comparison note); judge.sh sets no SPECS_REF.
VERIFIED_LINE = "engineering-loop: verified (default branch comparison: not compared)"


def judge(kind):
    """Run judge.sh on one fixture against this checkout and return (exit code, output)."""
    done = subprocess.run([BASH, JUDGE, ROOT, kind], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          check=False)
    return done.returncode, done.stdout + done.stderr


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class DogfoodFixtures(unittest.TestCase):
    """The pair: the forged record is refused with exit 1 and its finding; the genuine one is accepted."""

    @unittest.skipUnless(BASH, "needs bash")
    def test_the_forged_fixture_is_refused_naming_the_edited_row(self):
        code, out = judge("forged")
        self.assertEqual(code, 1, out)
        self.assertIn("verify.md row 1 (R1) is not the row that was sealed", out)
        self.assertIn("engineering-loop: not verified: 1 finding(s)", out)

    @unittest.skipUnless(BASH, "needs bash")
    def test_the_genuine_fixture_is_accepted(self):
        code, out = judge("genuine")
        self.assertEqual(code, 0, out)
        self.assertIn(VERIFIED_LINE, out.splitlines())

    def test_the_forged_rows_are_the_genuine_rows_before_the_hand_edit(self):
        failed = read(os.path.join(FIXTURES, "rows-failed.md"))
        edited = failed.replace("| 0 passed, 1 failed |", "| yes: 1 passed |").replace("| fail | NameError |", "| pass | |")
        self.assertEqual(edited, read(os.path.join(FIXTURES, "rows-genuine.md")))

    def test_judge_runs_the_ci_flags_of_the_adopter_example(self):
        flags = lambda text: re.findall(r"--[a-z-]+", text)  # noqa: E731
        ours = re.search(r" ci \\\n(.*?)\n\n", read(JUDGE) + "\n", re.S).group(1)
        theirs = " ".join(read(EXAMPLE).split("Judge the verify record")[1].split("run: >-")[1].split())
        self.assertEqual(flags(ours), flags(theirs))


class DogfoodJob(unittest.TestCase):
    """The ci.yml job runs the base checkout's checker on both fixtures and is green only if each does what it should."""

    def test_the_job_runs_on_ubuntu_with_the_checker_from_the_base_and_both_fixtures(self):
        text = job("verify-record-dogfood")
        self.assertIn("runs-on: ubuntu-24.04", text)
        self.assertIn("ref: ${{ github.event.pull_request.base.sha || github.sha }}", text)
        self.assertNotIn("windows", text)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("permissions:", text)
        self.assertIn("judge.sh checker forged", text)
        self.assertIn("judge.sh checker genuine", text)

    def test_the_forged_step_demands_exit_1_and_the_finding_and_the_genuine_step_the_verified_line(self):
        text = job("verify-record-dogfood")
        self.assertIn('test "$status" -eq 1', text)
        self.assertIn('grep -F "is not the row that was sealed"', text)
        self.assertIn('grep -F "engineering-loop: not verified:"', text)
        self.assertIn(f'grep -Fx "{VERIFIED_LINE}"', text)

    def test_the_genuine_step_requires_exit_0_and_does_not_pipe_the_judge(self):
        step = job("verify-record-dogfood").split("A genuine record passes")[1]
        self.assertIn('genuine > "$RUNNER_TEMP/genuine.log" || status=$?', step)
        self.assertIn('test "$status" -eq 0', step)
        self.assertNotIn("| tee", step)
