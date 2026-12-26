"""A test that failed before only because a name was missing is called a test of new code, and a reader always reads it."""
import re
import unittest

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_samples import CHANGE, NEW_TEST, PYTEST, SHOUT, SOURCE, UNITTEST, Project

from lean_walk import next_line
from test_lean_walk import Walking

import lean_facts_new_name as new_name
import lean_reader

NAMES = {"shout", "loud", "Loud", "greet", "strip"}
# (label, the end of a failure's text at the base): each only says that something new is not there
MISSING = [
    ("function of a module", "AttributeError: module 'app' has no attribute 'shout'"),
    ("method", "AttributeError: 'Greeter' object has no attribute 'shout'. Did you mean: 'shut'?"),
    ("import", "ImportError: cannot import name 'shout' from 'app' (/x/app.py)"),
    ("name taken out of an import", "NameError: name 'shout' is not defined"),
    ("module", "ModuleNotFoundError: No module named 'louder'"),
    ("parameter", "TypeError: greet() got an unexpected keyword argument 'loud'"),
    ("one more argument", "TypeError: greet() takes 1 positional argument but 2 were given"),
    ("pytest", "E       AttributeError: module 'app' has no attribute 'shout'\n\ntests/test_a.py:7: AttributeError"),
    ("js function", "TypeError: app.shout is not a function\n    at Test.run (node:internal/x:1:1)"),
    ("js bundled", "TypeError: (0 , _app.shout) is not a function"),
    ("js name", "ReferenceError: shout is not defined"),
    ("go", "./a_test.go:6:9: undefined: shout"),
    ("ruby", "NoMethodError: undefined method 'shout' for module App"),
    ("php", "Error: Call to undefined function shout()"),
]
# a wrong result, or an error that says something of the code as it was
WRONG = [
    ("a value", "AssertionError: 'a b' != 'a-b'"),
    ("a value, a name in its words", "AssertionError: 'shout' not found in 'greet'"),
    ("no error raised", "AssertionError: ValueError not raised"),
    ("nothing came back", "AttributeError: 'NoneType' object has no attribute 'strip'"),
    ("a list came back", "AttributeError: 'list' object has no attribute 'strip'"),
    ("a name the change does not add", "AttributeError: module 'app' has no attribute 'other'"),
    ("the code failed", "ZeroDivisionError: division by zero"),
    ("a wrong value after a name was caught", "AttributeError: module 'app' has no attribute 'shout'\n\nDuring handling "
     "of the above exception, another exception occurred:\n\nAssertionError: 1 != 2"),
    ("js value", "AssertionError [ERR_ASSERTION]: Expected values to be strictly equal:\n'a' !== 'b'"),
    ("pytest value", "E       AssertionError: assert 'a b' == 'a-b'\n\ntests/test_a.py:7: AssertionError"),
]
LOUD = SOURCE.replace("'hello '", "'HELLO '")
LOUD_TEST = NEW_TEST.replace("app.shout('a'), 'HELLO A'", "app.greet('a'), 'HELLO a'")


class Texts(unittest.TestCase):
    """What one failure's text says."""

    def test_a_missing_name(self):
        for label, err in MISSING:
            with self.subTest(label):
                self.assertTrue(new_name.only("Traceback (most recent call last):\n  File \"t.py\", line 3\n" + err,
                                              NAMES, ["louder.py"]))

    def test_a_wrong_result(self):
        for label, err in WRONG:
            with self.subTest(label):
                self.assertFalse(new_name.only(err, NAMES, ["louder.py"]))


class Points(unittest.TestCase):
    """With the tests really run."""

    def point(self, **more):
        (row,) = Project(self, **more).take()["points"]
        return row

    def test_a_test_of_a_new_function_is_shown_and_named_for_what_it_is(self):
        imported = NEW_TEST.replace("import app\n", "from app import shout\n").replace("app.shout", "shout")
        for command, test in ((UNITTEST, NEW_TEST), (UNITTEST, imported), (PYTEST, NEW_TEST), (PYTEST, imported)):
            with self.subTest(command=command, test=test[17:40]):
                row = self.point(change={**CHANGE, "tests/test_shout.py": test}, commands=command)
                self.assertEqual((row["state"], row.get("by")), ("shown", "new-code"))
                self.assertIn("a test of new code: before the change it failed only because `shout` was not there",
                              row["why"])

    def test_a_test_that_was_red_for_a_wrong_result_is_not(self):
        row = self.point(change={"app.py": LOUD, "tests/test_greet.py": LOUD_TEST},
                         shown="P1: tests/test_greet.py::Shout::test_shout")
        self.assertEqual((row["state"], row.get("by"), row["why"]), ("shown", None, ""))

    def test_one_test_red_for_a_wrong_result_is_enough(self):
        row = self.point(change={"app.py": CHANGE["app.py"].replace("'hello '", "'HELLO '"),
                                 "tests/test_shout.py": NEW_TEST, "tests/test_loud.py": LOUD_TEST},
                         shown=f"P1: {SHOUT}, tests/test_loud.py::Shout::test_shout")
        self.assertEqual((row["state"], row.get("by"), row["why"]), ("shown", None, ""))

    def test_the_reader_is_wanted_for_it_whatever_else_changed(self):
        facts = Project(self).take()
        self.assertEqual(lean_reader.wanted("", facts, "", {}), "P1 is shown only by a test of new code")

    def test_a_test_that_checks_nothing_orders_the_reader_though_only_a_test_is_new(self):
        nothing = NEW_TEST.replace("self.assertEqual(app.shout('a'), 'HELLO A')", "self.assertTrue(True)")
        facts = Project(self, change={"tests/test_shout.py": nothing}, points="P1: Add a test for greet.").take()
        self.assertEqual(facts["points"][0]["state"], "shown")
        self.assertEqual(lean_reader.wanted("", facts, "", {}), "P1 is shown only by a test that checks little")

    def test_a_real_test_alone_still_orders_none(self):
        real = NEW_TEST.replace("app.shout('a'), 'HELLO A'", "app.greet('b'), 'hello b'")
        facts = Project(self, change={"tests/test_shout.py": real}, points="P1: Add a test for greet.").take()
        self.assertEqual((facts["points"][0]["state"], lean_reader.wanted("", facts, "", {})), ("shown", ""))


HELPER = "def _joined(text):\n    return text\n\n\ndef slugify(text):\n    return _joined(text)\n"
HOLLOW = ("import unittest\n\nfrom slug import _joined\n\n\nclass Words(unittest.TestCase):\n"
          "    def test_words(self):\n        self.assertEqual(_joined('a'), 'a')\n")


class Moving(Walking):
    """A run whose change moves the fault and fixes nothing."""

    def moved_not_fixed(self):
        """Move the faulty line into a helper as it is and test the helper on an input that was never wrong."""
        out = self.to_build()
        self.build(out, code=HELPER)
        write(self.repo, "tests/test_slug.py", HOLLOW)
        return self.step(next_line(out))


class Walk(Moving):
    """The program can't see that nothing is fixed; it says what the test is and has the change read."""

    def test_the_faulty_line_moved_into_a_helper_goes_to_the_reader_with_that_row(self):
        out = self.moved_not_fixed()
        self.assertEqual([(row["state"], row.get("by")) for row in self.record()["facts"]["points"]],
                         [("shown", "new-code")])
        self.assertIn("Reader: P1 is shown only by a test of new code.", out)
        with open(re.search(r"Read (.+/reader\.md) and", out).group(1), encoding="utf-8") as handle:
            asked = handle.read()
        self.assertIn("P1: slugify joins the words with a hyphen (tests/test_slug.py::test_words)", asked)
        self.assertIn("would the test fail if it did not", asked)


if __name__ == "__main__":
    unittest.main()
