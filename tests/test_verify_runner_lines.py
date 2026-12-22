"""ran_verdict reads the summaries of PHPUnit, CTest, Minitest, XCTest, ExUnit and single go and bats lines."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
from verify_record_ran import ran_verdict  # noqa: E402

SAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "runner_output")
PASSES = ("pass", "pass-with-skip")
LINES = {  # the line an agent quotes
    "phpunit": "OK (5 tests, 8 assertions)",
    "ctest": "100% tests passed, 0 tests failed out of 5",
    "minitest": "5 runs, 8 assertions, 0 failures, 0 errors, 0 skips",
    "xctest": "Executed 5 tests, with 0 failures (0 unexpected) in 0.001 (0.002) seconds",
    "exunit": "5 tests, 0 failures",
    "go": "--- PASS: TestParse (0.00s)",
    "bats": "ok 1 returns an error on empty input",
}
REFUSED = (
    "OK (0 tests, 0 assertions)", "Tests: 2, Assertions: 2, Failures: 1.", "Tests: 2, Assertions: 0, Skipped: 2.",
    "Tests: 2, Assertions: 0, Incomplete: 2.", "Tests: 3, Assertions: 3, Errors: 1.", "No tests executed!",
    "FAILURES! Tests: 2, Assertions: 2", "Tests: 1, Assertions: 0, Warnings: 1.",
    "0% tests passed, 2 tests failed out of 2", "99% tests passed, 1 tests failed out of 200",
    "100% tests passed, 0 tests failed out of 0", "No tests were found!!!",
    "100% tests passed, 0 tests failed out of 1 The following tests did not run: 1 - a (Skipped)",
    "0 runs, 0 assertions, 0 failures, 0 errors, 0 skips", "2 runs, 0 assertions, 0 failures, 0 errors, 2 skips",
    "5 runs, 8 assertions, 1 failures, 0 errors, 0 skips", "5 runs, 8 assertions, 0 failures, 1 errors, 0 skips",
    "Executed 0 tests, with 0 failures (0 unexpected)", "Executed 3 tests, with 3 tests skipped and 0 failures",
    "Executed 3 tests, with 1 failure (1 unexpected)", "Executed 5 tests, with 0 failures Executed 1 test, with 1 failure",
    "0 tests, 0 failures", "2 tests, 0 failures, 2 skipped", "2 tests, 0 failures, 2 excluded",
    "2 tests, 0 failures (2 excluded)", "5 tests, 1 failure", "5 tests, 0 failures, 5 invalid", "0 failures",
    "--- FAIL: TestParse (0.00s)", "--- SKIP: TestParse (0.00s) PASS ok ex 0.003s",
    "--- PASS: TestA (0.00s) --- FAIL: TestB (0.00s)", "testing: warning: no tests to run PASS ok ex 0.002s",
    "not ok 1 parses the file", "1..0", "ok 1 parses the file # skip", "ok 1 parses the file # TODO later",
    "ok 1 first not ok 2 second", "ok 1 parses the file, 2 tests failed", "ok 1 parses the file but did not run",
    "ok 1 parses the file exit status 1", "ok 1", "ok 0 nothing", "ok 3 of 5 tests passed", "ok 1 parses, 4 skipped",
    "ok 1 parses the file, 0 passed", "Tests: 2, Assertions: 0, Risky: 2.",
)


class Samples(unittest.TestCase):
    def test_every_sample_reads_as_what_it_is(self):
        for runner in sorted(os.listdir(SAMPLES)):
            folder = os.path.join(SAMPLES, runner)
            if not os.path.isdir(folder):
                continue
            names = sorted(os.listdir(folder))
            self.assertTrue({"pass.txt", "fail.txt", "nothing.txt"} <= set(names), runner)
            for name in names:
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    text = " ".join(handle.read().split())
                with self.subTest(f"{runner}/{name}"):
                    why = ran_verdict(text)
                    if name[:-4] in PASSES:
                        self.assertIsNone(why)
                    else:
                        self.assertIsNotNone(why)

    def test_the_summary_line_alone_is_a_pass(self):
        for runner, line in LINES.items():
            with self.subTest(runner):
                self.assertIsNone(ran_verdict(line))

    def test_nothing_ran_all_skipped_or_a_failure_is_never_a_pass(self):
        for line in REFUSED:
            with self.subTest(line):
                self.assertIsNotNone(ran_verdict(line))


if __name__ == "__main__":
    unittest.main()
