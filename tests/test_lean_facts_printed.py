"""What real runners print at their end, recorded with the version in the file's name, is counted and named."""
import os
import time
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import lean_facts  # noqa: F401  (the scripts' folder)

import lean_facts_printed as printed
import lean_facts_runners as runners
import lean_tests

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean_printed")
# file: (passed, failed, skipped, the red tests)
RECORDED = {
    "mocha-12.0.3": (2, 2, 1, {'hooked "before each" hook for "never"', "slug deep two, words"}),
    "minitest-5.20.0": (2, 2, 1, {"OldTest#test_boom", "OldTest#test_red"}),
    "test-unit-3.6.1": (1, 2, 1, {"test_boom(SlugTest)", "test_red(SlugTest)"}),
    "rspec-3.13.7": (1, 1, 1, {"spec/a_spec.rb Slug deep red"}),
    "rspec-3.13.7-dead": (0, 1, 0, {"./spec/b_spec.rb"}),
    "phpunit-12.5.50": (2, 3, 1, {"SlugTest::testBoom", "SlugTest::testRed", "SlugTest::testRows@two"}),
    "phpunit-12.5.50-green": (1, 0, 0, set()),
    "jest-30.5.2": (2, 3, 1, {"./dead.test.js", "hooked › never", "slug › deep › two, words"}),
    "vitest-5.1.2": (2, 3, 1, {"a.test.js > hooked > never", "a.test.js > slug > deep > two, words",
                               "dead.test.js [ dead.test.js ]"}),
    "pytest-9.1.1": (1, 2, 1, {"tests/test_a.py::A::test_boom", "tests/test_a.py::A::test_red"}),
    "pytest-9.1.1-q": (1, 2, 1, {"tests/test_a.py::A::test_boom", "tests/test_a.py::A::test_red"}),
    "unittest-3.13": (1, 2, 1, {"test_boom (test_a.A.test_boom)", "test_red (test_a.A.test_red)"}),
    "go-1.24.7": (1, 3, 0, {"TestRed", "TestRed/deep_one", "sample/bad [build failed]"}),
}
MOCHA = "\n\n  {} passing (4ms)\n  {} failing\n\n{}\n\n"


def recorded(name):
    """Return one recorded output."""
    with open(os.path.join(HERE, f"{name}.txt"), encoding="utf-8") as handle:
        return handle.read()


def ran(out, code=1, line="make test"):
    """Return a judged run whose runner reported nothing but printed this."""
    run = {"line": line, "tests": [], "loads": {}, "whole": True, "read": False, "expected": False, "ran": True,
           "out": out, "limit": 9, "tally": printed.tally(out)}
    lean_tests.judge(run, code)
    return run


def mocha(passed, *red):
    """Return what mocha prints of so many green and these red tests."""
    return MOCHA.format(passed, len(red), "\n".join(f"  {at}) {name}:\n     Error: x" for at, name in enumerate(red, 1)))


class Recorded(unittest.TestCase):
    """The end each runner prints."""

    def test_every_recorded_end_is_counted_and_its_red_tests_named(self):
        self.assertEqual(sorted(RECORDED), sorted(name[:-4] for name in os.listdir(HERE)))
        for name, (passed, failed, skipped, reds) in RECORDED.items():
            for text in (recorded(name), recorded(name).replace("\n", "\r\n")):
                with self.subTest(name):
                    self.assertEqual(printed.tally(text), {"passed": passed, "failed": failed, "skipped": skipped,
                                                           "reds": reds})

    def test_lines_that_begin_with_who_said_them(self):
        for who in ("web:test: ", "@acme/web:test: ", "web-1  | "):
            for name, (passed, failed, _, reds) in RECORDED.items():
                with self.subTest(who=who, name=name):
                    found = printed.tally("".join(f"{who}{line}\n" for line in recorded(name).split("\n")))
                    self.assertEqual((found["passed"], found["failed"], found["reds"]), (passed, failed, reds))

    def test_two_runners_behind_one_command_are_counted_together(self):
        found = printed.tally(recorded("pytest-9.1.1") + recorded("mocha-12.0.3"))
        self.assertEqual((found["passed"], found["failed"], len(found["reds"])), (3, 4, 4))

    def test_other_output_is_no_end_of_a_runner(self):
        for out in ("", "done\n", "3 passing thoughts\n", "compiled 4 tests\nOK\n", "Tests: see the wiki\n"):
            with self.subTest(out):
                self.assertIsNone(printed.tally(out))

    def test_names_that_do_not_match_the_count_are_not_used(self):
        found = printed.tally(mocha(3, "one") .replace("1 failing", "2 failing"))
        self.assertEqual((found["failed"], found["reds"]), (2, None))


class Cargo(unittest.TestCase):
    """cargo 1.97 leaves the targets after a red one, unless told to go on; its end says which it was."""

    RED = ("     Running tests/a.rs (target/debug/deps/a-1)\n\nrunning 1 test\ntest red ... FAILED\n\nfailures:\n    red\n\n"
           "test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n\n"
           "error: test failed, to rerun pass `--test a`\n")
    REST = ("     Running tests/b.rs (target/debug/deps/b-1)\n\nrunning 1 test\ntest green ... ok\n\n"
            "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n\n"
            "error: 1 target failed:\n    `--test a`\n")

    def test_what_started_it_does_not_matter(self):
        for out, names, cut in ((self.RED, ["red"], True), (self.RED + self.REST, ["red", "green"], False)):
            with self.subTest(names):
                run = {"line": "make test", "out": out}
                runners.read_results(run, "make test\ntest:\n\t./all\n", HERE, "none", "none")
                self.assertEqual(([one["name"] for one in run["tests"]], run["read"], run["cut"]), (names, True, cut))


class Judged(unittest.TestCase):
    """A run that only prints is told apart from one that ran nothing."""

    def test_a_red_run_with_nothing_green_did_run(self):
        self.assertEqual((ran(mocha(0, "one"))["ran"], ran("\n  0 passing (1ms)\n")["ran"]), (True, False))

    def test_a_known_runner_that_printed_its_end_reported_a_result(self):
        run = ran(recorded("jest-30.5.2"))
        self.assertEqual((run["ran"], run["end"]), (True, "fail"))


class Compared(unittest.TestCase):
    """Before and after of a command whose passing tests have no name."""

    def test_what_is_newly_red_is_broken_and_the_rest_is_quiet(self):
        was = ran(mocha(2, "old red"))
        self.assertEqual(printed.compared(was, ran(mocha(1, "old red", "new red")))[0], ["`make test`: new red"])
        self.assertEqual(printed.compared(was, ran(mocha(2, "new red")))[0], ["`make test`: new red"])
        for now in (ran(mocha(2, "old red")), ran(mocha(4, "old red")), ran("\n  3 passing (4ms)\n", 0)):
            self.assertEqual(printed.compared(was, now), ([], "", True))

    def test_fewer_green_tests_are_said_though_nothing_new_is_red(self):
        self.assertIn("1 tests pass", printed.compared(ran(mocha(2, "red")), ran(mocha(1, "red")))[0][0])
        green = ran("\n  5 passing (4ms)\n", 0)
        self.assertEqual(printed.compared(green, ran("\n  4 passing (4ms)\n", 0))[0],
                         ["`make test`: 4 tests pass, 5 did before"])
        self.assertEqual(printed.compared(green, ran("\n  6 passing (4ms)\n", 0)), ([], "", True))

    def test_a_silent_command_red_on_both_sides_cannot_be_told(self):
        broken, why, passed = printed.compared(ran("no\n"), ran("no\n"))
        self.assertEqual((broken, passed), ([], False))
        self.assertIn("does not say which tests pass", why)
        self.assertEqual(printed.compared(ran("ok\n", 0), ran("no\n"))[0], ["`make test`"])


class Hostile(unittest.TestCase):
    """Long output is read in little time."""

    def test_long_output(self):
        long = 60_000
        started = time.monotonic()
        for out in ("\n" * long, " " * long, "  1) a\n" * long, "  1) " + "a\n      " * long, " failing" * long,
                    "FAIL " * long, "FAIL a\n\n" * long, "1 passed, " * long, "Tests: 1, Assertions: 1" * long,
                    "  1) Failure:\n" * long, "rspec a.rb" * long, "a.rb:1:in " * long, "/" * long, "Tests  1 " * long,
                    "FAILED (" + "a=1, " * long, "1 examples, 1 failures\n" * long, "--- FAIL: a" * long):
            printed.tally(out)
            runners.RUBY_DIED.search(out)
            runners.not_loaded(out, HERE, {"mocha"})
        self.assertLess(time.monotonic() - started, 5)


if __name__ == "__main__":
    unittest.main()
