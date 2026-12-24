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

    def test_with_none_named_it_stands_all_the_same(self):
        out = self.step(self.first())
        self.put(named(out, "points.md"), FORM.format(request=f"{REQUEST} {NO_PR}", limits="none"))
        self.assertIn("builds", self.step(next_line(out)))
        self.assertEqual(self.record()["points"]["limits"], ["no pull request"])


class Standing(Walking):
    """A limit the program itself reads in the request stands, whatever the lead writes."""

    def points(self, out, request, limits):
        self.put(self.file, FORM.format(request=request, limits=limits))
        return self.step(next_line(out))

    def opened(self, request, limits="none"):
        out = self.step(self.first())
        self.file = named(out, "points.md")
        return self.points(out, request, limits)

    def ended(self, out, code=None):
        """Build and go to the end; return the last words."""
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.lower().split())\n")
        write(self.repo, "tests/test_slug.py", TEST)
        self.put(named(out, "shown.md"), "P1: tests/test_slug.py::test_words\n")
        return self.finish(self.step(next_line(out)))

    def pushed(self):
        return any(line.startswith("git push") for line in self.typed)

    def test_the_lead_leaving_the_line_out_or_saying_none_changes_nothing(self):
        out = self.opened(f"{REQUEST} Do not push.")
        self.assertIn("builds", out)
        self.assertEqual(self.record()["points"]["limits"], ["no push", "no pull request"])
        self.build(out)
        self.step(next_line(out))
        self.shell("git add -A && git commit -q -s -m x")
        self.refused("git push -u origin loop/slug", "no push")

    def test_the_end_says_it_kept_to_the_limit_and_counts_no_point_for_it(self):
        last = self.ended(self.opened(f"{REQUEST} {NO_PR}"))
        self.assertIn("The one point is done and shown", last)
        self.assertIn("No pull request, as you asked", last)
        self.assertFalse(any(line.startswith("gh pr create") for line in self.typed))

    def test_a_wish_that_writes_none_carries_it_over(self):
        out = self.opened(f"{REQUEST} Do not push.", "no push")
        out = self.step(self.first("--wish"))
        last = self.ended(self.points(out, f"{REQUEST} Do not push. Thanks again.", "none"))
        self.assertIn("Not pushed, as you asked", last)
        self.assertFalse(self.pushed())

    def test_the_persons_plain_words_in_a_wish_lift_it_and_that_is_said(self):
        self.opened(f"{REQUEST} Do not push.", "no push")
        out = self.step(self.first("--wish"))
        out = self.points(out, f"{REQUEST} Do not push. You may push now.", "none")
        self.assertEqual(self.record()["points"]["limits"], ["no pull request"])
        last = self.ended(out)
        self.assertIn('A limit was lifted by these words: "You may push now."', last)
        self.assertTrue(self.pushed())

    def test_words_the_program_cannot_be_sure_of_are_asked_about_and_then_named(self):
        request = f"{REQUEST} The export must run without committing."
        out = self.step(self.first())
        self.file = named(out, "points.md")
        form = FORM.replace("Files:", "P2: The export must run without committing\nFiles:")
        self.put(self.file, form.format(request=request, limits="none"))
        back = self.step(next_line(out), code=1)
        self.assertIn("The request says: no commit", back)
        out = self.step(next_line(back))
        self.assertEqual(self.record()["points"]["limits"], [])
        self.assertEqual(self.record()["points"]["unheld"], ["The export must run without committing."])

    def test_the_product_is_no_limit_and_is_not_asked_about(self):
        out = self.step(self.first())
        self.file = named(out, "points.md")
        form = FORM.replace("Files:", "P2: Do not push the item\nFiles:")
        self.put(self.file, form.format(request=f"{REQUEST} Do not push the item.", limits="none"))
        self.assertIn("builds", self.step(next_line(out)))
        self.assertEqual(self.record()["points"]["limits"], [])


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
        self.assertEqual(lean_points.missing(NO_PR + " You may push now.", []), [])


if __name__ == "__main__":
    unittest.main()
