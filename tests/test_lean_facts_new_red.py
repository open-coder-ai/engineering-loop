"""No red test goes out unseen: a new or changed test that fails on the change, named or not, and a red command."""
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, PY, PYTEST, SHOUT, UNITTEST, Project, lean_facts

RUNNERS = (("unittest", UNITTEST), ("pytest", PYTEST))
UNNAMED = ("\n    def test_empty(self):\n        self.assertEqual(app.shout(''), 'x')\n")
FOUND = NEW_TEST + UNNAMED  # the found walk: two new tests, one passes, one fails, only the first is named
RED = "tests/test_shout.py::Shout::test_empty"
EXTRA = "\n    def test_more(self):\n        self.assertTrue(app.greet('b'))\n"  # alters an old test file


class NewRed(unittest.TestCase):
    """A test the change brings and that fails is a fact, stops the run, and nothing says done over it."""

    def red(self, facts):
        return [row["test"] for row in facts["new_tests"]["red"]]

    def held(self, facts, name):
        """The run is sent back while tries are left and nothing is published when none are."""
        for tries_left in (True, False):
            self.assertTrue(any(name in line for line in lean_facts.blocking(facts, tries_left)), facts)
        self.assertEqual([row["state"] for row in facts["points"] if row["state"] == "shown"], [], facts)

    def test_an_unnamed_new_test_that_fails_is_seen(self):
        for runner, command in RUNNERS:
            for label, more in (("old files untouched", {}), ("an old file altered too", {
                    "tests/test_greet.py": OLD_TEST + EXTRA})):
                with self.subTest(runner=runner, case=label):
                    facts = Project(self, change={**CHANGE, "tests/test_shout.py": FOUND, **more},
                                    commands=command).take()
                    self.assertEqual(self.red(facts), [RED], facts)
                    self.assertIn("AssertionError", facts["new_tests"]["red"][0]["why"])
                    self.assertEqual(facts["old_tests"]["broken"], [])
                    self.held(facts, "test_empty")

    def test_honest_new_tests_are_counted_and_nothing_is_red(self):
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, commands=command).take()
                self.assertEqual(facts["new_tests"], {"count": 1, "red": [], "errors": []}, facts)
                self.assertEqual(facts["points"][0]["state"], "shown")
                self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_new_file_that_does_not_load_is_seen(self):
        for runner, command in RUNNERS:
            with self.subTest(runner):
                broken = "import app\nfrom app import no_such_thing\n\n\ndef test_x():\n    pass\n"
                facts = Project(self, change={**CHANGE, "tests/test_more.py": broken}, commands=command).take()
                self.assertEqual(self.red(facts), ["tests/test_more.py"], facts)
                self.held(facts, "tests/test_more.py")

    def test_a_red_command_without_a_red_test_is_a_line_of_its_own(self):
        for label, more in (("old files untouched", {}),
                            ("an old file altered too", {"tests/test_greet.py": OLD_TEST + EXTRA})):
            with self.subTest(label):
                leaves = NEW_TEST + "\n\nimport atexit, os\natexit.register(os._exit, 3)\n"
                facts = Project(self, change={**CHANGE, "tests/test_shout.py": leaves, **more}).take()
                self.assertEqual(facts["new_tests"]["red"], [], facts)
                self.assertEqual([row["command"] for row in facts["new_tests"]["errors"]] != [], True, facts)
                self.held(facts, "ends with an error on the change")

    def test_a_runner_nobody_reads_that_turns_red_with_the_new_test_is_said(self):
        check = "import glob, sys\nfor name in glob.glob('t/*.py'):\n    exec(open(name).read())\n"
        base = {"app.py": BASE["app.py"], "run.py": check, "t/old.py": "import app\n"}
        facts = Project(self, base=base, change={"app.py": ADDED, "t/new.py": "raise SystemExit(1)\n"},
                        commands=f"{PY} run.py", shown="P1: no test: x\n").take()
        self.assertTrue(facts["new_tests"]["errors"] or facts["old_tests"]["broken"], facts)
        self.assertTrue(lean_facts.blocking(facts, False))

    def test_a_flaky_new_test_that_passes_alone_does_not_count(self):
        once = ("\n    def test_once(self):\n        import os\n        mark = os.path.join(os.path.expanduser('~'), "
                "{mark!r})\n        seen = os.path.exists(mark)\n        open(mark, 'w').close()\n"
                "        self.assertTrue(seen)\n")
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, change={**CHANGE, "tests/test_shout.py": NEW_TEST + once.format(
                    mark=f"lean-flaky-{runner}")}, commands=command).take()
                self.assertEqual(facts["new_tests"], {"count": 2, "red": [], "errors": []}, facts)
                self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_test_that_finds_a_bug_is_held_the_same_way(self):
        finds = OLD_TEST + "\n    def test_empty_name(self):\n        self.assertEqual(app.greet(''), 'hello')\n"
        facts = Project(self, change={"tests/test_greet.py": finds}, points="P1: add a test",
                        shown="P1: tests/test_greet.py::Greet::test_empty_name\n").take()
        self.assertEqual(self.red(facts), ["tests/test_greet.py::Greet::test_empty_name"], facts)
        self.held(facts, "test_empty_name")

    def test_a_test_red_before_is_said_and_never_blocks(self):
        red = OLD_TEST + "\n    def test_red(self):\n        self.fail('already')\n"
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, base={**BASE, "tests/test_greet.py": red},
                                change={**CHANGE, "tests/test_greet.py": red + EXTRA}, commands=command,
                                shown=f"P1: {SHOUT}\n").take()
                self.assertEqual(len(facts["old_tests"]["red_before"]), 1, facts)
                self.assertEqual((facts["new_tests"]["red"], facts["new_tests"]["errors"]), ([], []), facts)
                self.assertEqual((facts["points"][0]["state"], lean_facts.blocking(facts)), ("shown", []))


if __name__ == "__main__":
    unittest.main()
