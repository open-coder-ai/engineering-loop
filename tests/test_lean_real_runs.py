"""Two faults seen in runs with real models: guard tests under a point, and a limit's own sentence as a point."""
import sys
import unittest

from helpers import SCRIPTS, write
from lean_walk import REQUEST, TEST, named, next_line
from test_lean_walk import OVER, Walking

sys.path.insert(0, SCRIPTS)
import lean_builder  # noqa: E402
import lean_limits  # noqa: E402
import lean_points  # noqa: E402

GUARD = "\n    def test_one_word_stays(self):\n        self.assertEqual(slugify('a'), 'a')\n"
NO_PR = "Please open no pull request."
FORM = ("Request:\n{request}\nP1: slugify joins the words with a hyphen\nFiles: slug.py, tests/test_slug.py\n"
        "Touches: none\nLimits: {limits}\nAssumed: none\n")
SHOWN = "The one point is done and shown"


class Guards(Walking):
    """Tests that pass without the change, named beside one that does not."""

    def built(self, shown, tests):
        out = self.to_build()
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.lower().split())\n")
        write(self.repo, "tests/test_slug.py", tests)
        self.put(named(out, "shown.md"), shown)
        return self.finish(self.step(next_line(out)))

    def test_a_guard_beside_a_red_test_leaves_the_point_shown_and_is_named(self):
        last = self.built("P1: tests/test_slug.py::test_words, tests/test_slug.py::test_one_word_stays\n",
                          TEST + GUARD)
        self.assertIn(OVER, last)
        self.assertIn(SHOWN, last)
        self.assertIn("shown by tests/test_slug.py::test_words (also passes without the change: "
                      "tests/test_slug.py::test_one_word_stays)", last)

    def test_an_old_test_that_passed_all_along_is_such_a_guard(self):
        last = self.built("P1: tests/test_slug.py::test_words, tests/test_old.py::test_a_word_stays\n", TEST)
        self.assertIn(SHOWN, last)
        self.assertIn("also passes without the change: tests/test_old.py::test_a_word_stays", last)

    def test_guards_alone_show_nothing(self):
        last = self.built("P1: tests/test_slug.py::test_one_word_stays\n", TEST + GUARD)
        self.assertNotIn(SHOWN, last)
        self.assertIn("passes without the change", last)

    def test_another_fault_beside_a_red_test_still_counts(self):
        last = self.built("P1: tests/test_slug.py::test_words, tests/test_slug.py::test_not_there\n", TEST)
        self.assertNotIn(SHOWN, last)

    def test_the_builder_is_told_what_stands_under_a_point(self):
        said = "\n".join(lean_builder.table()["prompt"])
        self.assertIn("Under a point name only tests that fail without your change", said)


class Limits(Walking):
    """A sentence that says a limit named under `Limits:`."""

    def test_the_sentence_of_a_named_limit_needs_no_point(self):
        out = self.step(self.first())
        self.put(named(out, "points.md"), FORM.format(request=f"{REQUEST} {NO_PR}", limits="no pull request"))
        out = self.step(next_line(out))
        self.assertIn("builds", out)

    def test_with_none_named_it_is_asked_about(self):
        out = self.step(self.first())
        self.put(named(out, "points.md"), FORM.format(request=f"{REQUEST} {NO_PR}", limits="none"))
        self.assertIn("The request says: no pull request", self.step(next_line(out), code=1))


class Sentences(unittest.TestCase):
    """says_only()."""

    def test_a_sentence_that_says_exactly_a_named_limit(self):
        for sentence in (NO_PR, "No PR for this one, please.", "I don't want a pull request.",
                         "Please do not create any pull request yet."):
            self.assertTrue(lean_limits.says_only(sentence, ["no pull request"]), sentence)
        self.assertTrue(lean_limits.says_only("Please make no commit.", ["no commit", "no push", "no pull request"]))

    def test_a_limit_and_something_else_still_needs_its_point(self):
        for sentence in ("Open no pull request and add a log line.", "The command must open no pull request twice.",
                         "Show the pull request number.", "Open a pull request.", "Do not push the item."):
            self.assertFalse(lean_limits.says_only(sentence, ["no push", "no pull request"]), sentence)

    def test_a_limit_not_named_is_not_held(self):
        self.assertFalse(lean_limits.says_only(NO_PR, []))
        self.assertFalse(lean_limits.says_only("Please do not push.", ["no pull request"]))
        self.assertEqual(lean_points.missing(NO_PR, [], limits=["no pull request"]), [])


if __name__ == "__main__":
    unittest.main()
