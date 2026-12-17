"""Tests for the optional preflight line 'Repeat new tests: k': a mixed result is flaky and the record is refused."""
import os
import re
import subprocess
import sys

from helpers import SCRIPTS, RepoCase, run_script, seal, write
from test_verify_record import R1, R2, SPEC, TABLE

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402

DETERMINISTIC = "import unittest\n\n\nclass Added(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"


def runs(spec, commit, *results):
    """Write one .run/repeat-N.txt per entry; an entry is a {test id: 'pass', 'fail' or 'skip'} dict."""
    for number, outcome in enumerate(results, 1):
        write(spec, f".run/repeat-{number}.txt",
              f"commit {commit}\n" + "".join(f"{result} {test}\n" for test, result in outcome.items()))


class RepeatNewTests(RepoCase):
    """verify_record.py check with and without a Repeat new tests line."""

    def setUp(self):
        """Put a spec in a specs repo."""
        super().setUp()
        _, project = self.specs_repo()
        self.spec = os.path.join(project, "001-export")
        write(self.spec, "spec.md", SPEC)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")

    def sha(self):
        """Return the commit the record is about."""
        return self.git("rev-parse", "HEAD")

    def record(self):
        """Write a stamped all-pass verify.md."""
        stamp = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)[1].strip()
        write(self.spec, "verify.md", "# Verify 001: Export\n\n" + stamp + "\n" + TABLE + R1 + "\n" + R2 + "\n")
        seal(self.spec)

    def check(self, *extra):
        """Run the check and return (exit code, output)."""
        code, out, err = run_script("verify_record.py", "check", self.spec, "--repo", self.repo, *extra)
        return code, out + err

    def refused(self, says, *extra):
        """Assert the check refuses and names the problem."""
        code, out = self.check(*extra)
        self.assertEqual(code, 1, out)
        self.assertIn(says, out)

    def preflight(self, value):
        """Write the project's preflight.md with a Repeat new tests line."""
        write(os.path.dirname(self.spec), "preflight.md", f"- Unit tests: `python -m unittest`\n- Repeat new tests: {value}\n")

    def test_no_line_is_byte_identical_to_a_project_with_no_preflight(self):
        self.record()
        before = self.check()
        write(os.path.dirname(self.spec), "preflight.md", "- Unit tests: `python -m unittest`\n")
        self.assertEqual(self.check(), before)
        self.assertEqual(before[0], 0)

    def test_all_pass_all_fail_and_a_deterministic_test_are_not_flaky(self):
        self.record()
        self.preflight("3")
        for outcome in ("pass", "fail"):
            runs(self.spec, self.sha(), *[{"t.A.one": outcome, "t.A.two": outcome}] * 3)
            code, out = self.check()
            self.assertEqual(code, 0, out)
            self.assertNotIn("flaky", out)

    def test_a_real_deterministic_test_run_k_times_is_never_reported_flaky(self):
        self.record()
        self.preflight("4")
        write(self.spec, "fixture/test_added.py", DETERMINISTIC)
        for number in range(1, 5):
            done = subprocess.run([sys.executable, "-m", "unittest", "-v", "test_added"], cwd=os.path.join(self.spec, "fixture"),
                                  capture_output=True, text=True, check=False)
            ids = re.findall(r"^(test_\w+) \((\S+)\) \.\.\. (ok|FAIL|ERROR)$", done.stderr, re.MULTILINE)
            write(self.spec, f".run/repeat-{number}.txt", f"commit {self.sha()}\n" +
                  "".join(f"{'pass' if got == 'ok' else 'fail'} {cls}.{name}\n" for name, cls, got in ids))
        self.assertEqual(self.check()[0], 0)

    def test_a_mixed_result_is_flaky_and_refused(self):
        self.record()
        self.preflight("3")
        runs(self.spec, self.sha(), {"t.A.one": "pass", "t.A.two": "pass"}, {"t.A.one": "fail", "t.A.two": "pass"},
             {"t.A.one": "pass", "t.A.two": "pass"})
        self.refused("flaky: t.A.one; not stamped")
        self.refused("flaky: t.A.one", "--merge")

    def test_missing_or_unequal_runs_are_refused(self):
        self.record()
        self.preflight("2")
        self.refused("repeat-1.txt is missing")
        runs(self.spec, self.sha(), {"t.A.one": "pass"})
        self.refused("repeat-2.txt is missing")
        runs(self.spec, self.sha(), {"t.A.one": "pass"}, {"t.A.one": "pass", "t.A.two": "pass"})
        self.refused("does not name the same tests")
        write(self.spec, ".run/repeat-2.txt", f"commit {self.sha()}\nmaybe t.A.one\n")
        self.refused("is not 'pass|fail|skip [test id]'")

    def test_a_task_that_added_no_test_passes_with_one_line(self):
        self.record()
        self.preflight("3")
        for number in (1, 2, 3):
            write(self.spec, f".run/repeat-{number}.txt", f"commit {self.sha()}\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("repeat new tests: no new test", out)

    def test_an_empty_repeat_file_names_no_commit_and_is_refused(self):
        self.record()
        self.preflight("2")
        for number in (1, 2):
            write(self.spec, f".run/repeat-{number}.txt", "" if number == 1 else f"commit {self.sha()}\n")
        self.refused("repeat-1.txt is not about commit")
        write(self.spec, ".run/repeat-1.txt", "\n\n")
        self.refused("repeat-1.txt is not about commit")

    def test_blank_lines_and_skips_are_accepted_and_a_skip_is_not_flaky(self):
        self.record()
        self.preflight("3")
        sha = self.sha()
        write(self.spec, ".run/repeat-1.txt", f"commit {sha}\n\npass t.A.one\nskip t.A.two\n\n")
        write(self.spec, ".run/repeat-2.txt", f"commit {sha}\npass t.A.one\npass t.A.two\n")
        write(self.spec, ".run/repeat-3.txt", f"\ncommit {sha}\npass t.A.one\nskip t.A.two\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertNotIn("flaky", out)
        write(self.spec, ".run/repeat-3.txt", f"commit {sha}\npass t.A.one\nfail t.A.two\n")
        self.refused("flaky: t.A.two")

    def test_files_from_another_commit_are_refused_and_fresh_ones_pass(self):
        self.record()
        self.preflight("2")
        runs(self.spec, "0" * 40, {"t.A.one": "pass"}, {"t.A.one": "pass"})
        self.refused("repeat-1.txt is not about commit")
        runs(self.spec, self.sha(), {"t.A.one": "pass"}, {"t.A.one": "pass"})
        self.assertEqual(self.check()[0], 0)

    def test_an_invalid_count_is_refused_with_one_line_never_ignored(self):
        self.record()
        for value in ("0", "1", "-3", "two", "21", "999999", "", "2.5", "3 4"):
            self.preflight(value)
            code, out = self.check()
            self.assertEqual(code, 1, value)
            self.assertIn("is not a whole number from 2 to 20", out)
            self.assertEqual(len(check_backlog.repeat_count(f"- Repeat new tests: {value}\n")[1:]), 1)
        self.assertEqual(check_backlog.repeat_count("- Unit tests: x\n"), (None, None))
        self.assertEqual(check_backlog.repeat_count("- Repeat new tests: 20\n"), (20, None))


if __name__ == "__main__":
    import unittest
    unittest.main()
