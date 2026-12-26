"""Five faults a fresh reader found in the facts: a person's file, a false "done", tests nobody said anything of."""
import glob
import os
import stat
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import (ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, PY, PYTEST, SOURCE, UNITTEST, Project,
                          lean_facts, write)

import lean_kinds

MINE = "API_KEY=the-only-copy-of-this\n"


class PersonsFile(unittest.TestCase):
    """A settings file in a copy is a copy: what a test writes there never reaches the person's."""

    def test_a_test_that_writes_its_env_file_leaves_the_persons_alone(self):
        writes = OLD_TEST + ("\n    def test_env(self):\n        import os, stat\n"
                             "        if os.name != 'nt':\n"
                             "            self.assertEqual(stat.S_IMODE(os.lstat('.env').st_mode), 0o600)\n"
                             "        with open('.env', 'w') as handle:\n            handle.write('MODE=test\\n')\n")
        project = Project(self, base={**BASE, ".gitignore": ".env\n", "tests/test_greet.py": writes})
        write(project.repo, {".env": MINE})
        own = tempfile.TemporaryDirectory()  # the temp folder of this test alone: tests beside it make copies too
        self.addCleanup(own.cleanup)
        with mock.patch.object(tempfile, "tempdir", own.name):
            facts = project.take()
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["red_before"]), ("pass", []), facts)
        with open(os.path.join(project.repo, ".env"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), MINE)
        self.assertEqual(glob.glob(os.path.join(own.name, "lean-facts-*")), [], "removed")


class NothingBuilt(unittest.TestCase):
    """A point that only holds the word is no request for a test."""

    def test_a_word_in_a_point_does_not_make_an_empty_test_the_work(self):
        empty = NEW_TEST.replace("app.shout('a'), 'HELLO A'", "len('abc'), 3")
        for request in ("Add a cover page to the report", "Add a spec page", "Add a test page to the site",
                        "Cover the report with a border"):
            with self.subTest(request):
                facts = Project(self, change={"tests/test_shout.py": empty}, points=f"P1: {request}").take()
                self.assertEqual(facts["points"][0]["state"], "not-shown", facts)

    def test_requests_for_tests_said_in_passing_and_their_twins(self):
        asks = ("Please add more tests too", "add a test as well", "raise the coverage by 10 percent",
                "Add tests please", "write a test also", "we need tests here", "add a test, please", "add more tests now")
        for request in asks:
            with self.subTest(request):
                self.assertTrue(lean_kinds.ASKS_TEST.search(request))
        for request in ("Add a test page as well", "show the cover image too", "add a test mode please",
                        "the spec sheet by email", "Add a test server here"):
            with self.subTest(request):
                self.assertFalse(lean_kinds.ASKS_TEST.search(request))

    def test_a_point_that_asks_for_a_test_still_reads_so(self):
        for request in ("Add a test that greet says hello", "add tests for greet", "Test that greet says hello",
                        "Cover greet with a test", "More unit tests for greet.", "Raise the coverage of greet"):
            with self.subTest(request):
                self.assertTrue(lean_kinds.ASKS_TEST.search(request))


class FailFast(unittest.TestCase):
    """Tests that did not run are never said to pass."""

    def test_a_run_that_stops_at_the_first_failure_is_not_a_pass(self):
        old = OLD_TEST + ("\n    def test_h_red(self):\n        self.fail('already')\n"
                          "\n    def test_zz_shout(self):\n        self.assertEqual(app.greet('b'), 'hello b')\n")
        broken = ADDED.replace("'hello ' + name", "'hello ' + name if name != 'b' else 'x'")
        for command in (UNITTEST + " -f", PYTEST + " -x"):
            with self.subTest(command):
                facts = Project(self, base={**BASE, "tests/test_greet.py": old},
                                change={**CHANGE, "app.py": broken}, commands=command).take()
                self.assertNotEqual(facts["old_tests"]["state"], "pass", facts)
                self.assertIn("first failure", facts["old_tests"]["why"])

    def test_the_flag_alone_with_nothing_red_is_a_pass(self):
        facts = Project(self, commands=UNITTEST + " -f").take()
        self.assertEqual(facts["old_tests"]["state"], "pass", facts)


class RedInTheSuite(unittest.TestCase):
    """A new test that fails only beside the others is said: the project's own command fails."""

    LEAKS = ("import sys\nimport unittest\n\n\nclass Order(unittest.TestCase):\n    def test_clean_state(self):\n"
             "        self.assertNotIn('tests.test_shout', sys.modules)\n")

    def test_it_is_said_whether_or_not_an_old_test_was_altered(self):
        for label, more in (("old files untouched", {}), ("an old file altered", {
                "tests/test_greet.py": OLD_TEST + "\n    def test_more(self):\n        self.assertTrue(app)\n"})):
            with self.subTest(label):
                facts = Project(self, change={**CHANGE, "tests/test_zz.py": self.LEAKS, **more}).take()
                said = facts["new_tests"]["errors"] + facts["new_tests"]["red"]
                self.assertTrue(said, facts)
                self.assertIn("test_clean_state", str(said))
                self.assertTrue(lean_facts.blocking(facts, False))


class Lint(unittest.TestCase):
    """Every lint command runs: a new error in a later one is not called old because an earlier one is red."""

    RED = "raise SystemExit(1)\n"
    NEW = "import sys\nsys.exit('shout' in open('app.py').read())\n"

    def lint(self, second):
        """Return the facts' lint and blocking under two lint commands, the first red before."""
        project = Project(self, base={**BASE, "one.py": self.RED, "two.py": second},
                          lint=f"{PY} one.py`, `{PY} two.py")
        facts = project.take()
        return facts["lint"], lean_facts.blocking(facts)

    def test_the_second_commands_new_error_blocks(self):
        found, blocks = self.lint(self.NEW)
        self.assertIn("two.py", found["why"], found)
        self.assertTrue(blocks)

    def test_both_red_before_stay_red_before(self):
        found, blocks = self.lint(self.RED)
        self.assertEqual((found["state"], found["why"], blocks), ("fail", lean_facts.RED_BEFORE, []), found)


if __name__ == "__main__":
    unittest.main()
