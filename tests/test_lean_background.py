"""Sentences that ask for nothing are background, said openly; the title follows the commit-subject setting."""
import os
import sys
import unittest

from helpers import SCRIPTS, write
from lean_end_case import LeanCase
from lean_walk import CODE, REQUEST, TEST, named, next_line
from test_lean_walk import OVER, Walking

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_points  # noqa: E402
import lean_end_data as data  # noqa: E402

STORY = "Our export is used by the finance people every Monday."
POLITE = "Thanks a lot for looking at this."
ASKS = "You should also log it."
LINES = ("Request:\n{request}\nP1: slugify joins the words with a hyphen\n{background}\nFiles: slug.py, "
         "tests/test_slug.py\nTouches: none\nAssumed: none\n")


def form(request, *background):
    """Return points.md with background lines."""
    return LINES.format(request=request, background="\n".join(f"Background: {one}" for one in background))


class Points(unittest.TestCase):
    """parse_points and missing."""

    def test_a_background_line_is_no_point_and_covers_its_sentence(self):
        held = lean_points.parse_points(form(f"{REQUEST} {STORY}", STORY))
        self.assertEqual([point["id"] for point in held["points"]], ["P1"])
        self.assertEqual(held["background"], [STORY])
        self.assertEqual(lean_points.missing(held["request"], held["points"], held["background"]), [])
        self.assertEqual(lean_points.missing(held["request"], held["points"]), [STORY])

    def test_background_and_limits_stand_in_the_one_form(self):
        text = form(f"{REQUEST} {STORY}", STORY).replace("Touches: none\n", "Touches: none\nLimits: no push\n")
        held = lean_points.parse_points(text)
        self.assertEqual((held["background"], held["limits"]), ([STORY], ["no push", "no pull request"]))
        self.assertEqual(held["touches"], [])

    def test_without_such_lines_the_form_is_as_it_was(self):
        self.assertEqual(lean_points.parse_points(form(REQUEST))["background"], [])

    def test_words_the_person_did_not_write_are_no_background(self):
        with self.assertRaisesRegex(lean_points.Wrong, "word for word"):
            lean_points.parse_points(form(REQUEST, "The export is fine as it is."))

    def test_a_request_line_that_starts_so_stays_in_the_request(self):
        request = f"Background: {STORY}\n{REQUEST}"
        held = lean_points.parse_points(form(request))
        self.assertEqual((held["request"], held["background"]), (request, []))

    def test_a_demand_word_marks_a_sentence_that_reads_like_a_wish(self):
        self.assertEqual(lean_points.wishful([STORY, ASKS, "It must stay fast."]), [ASKS, "It must stay fast."])


class Walks(Walking):
    """From the first line to the end."""

    def points_with(self, request, *background):
        out = self.step(self.first())
        file = named(out, "points.md")
        self.put(file, form(request, *background))
        return out, file

    def test_background_is_said_openly_at_the_end(self):
        out, _ = self.points_with(f"{REQUEST} {STORY} {POLITE}", STORY, POLITE)
        out = self.step(next_line(out))
        self.assertIn("builds", out)
        self.build(out)
        last = self.finish(self.step(next_line(out)))
        self.assertIn(OVER, last)
        self.assertIn(f'Read as background, not as a wish: "{STORY}", "{POLITE}".', last)
        self.assertIn("The one point is done and shown", last)

    def test_a_limit_said_in_a_new_wish_is_kept_to(self):
        out = self.to_build()
        out = self.step(self.first("--wish"))
        said = form(f"{REQUEST} Do not push it.").replace("Touches: none\n", "Touches: none\nLimits: no push\n")
        self.put(named(out, "points.md"), said)
        out = self.step(next_line(out))
        self.build(out)
        last = self.finish(self.step(next_line(out)))
        self.assertIn("Not pushed, as you asked", last)
        self.assertFalse(any(line.startswith("git push") for line in self.typed), self.typed)

    def test_a_sentence_that_reads_like_a_wish_is_asked_about_once(self):
        out, _ = self.points_with(f"{REQUEST} {ASKS}", ASKS)
        held = self.step(next_line(out), code=1)
        self.assertIn(ASKS, held)
        self.assertIn("reads like a wish", held)
        self.assertIn("builds", self.step(next_line(held)))

    def test_a_background_sentence_a_limit_and_a_new_wish_in_one_run(self):
        out = self.step(self.first())
        file = named(out, "points.md")
        said = form(f"{REQUEST} {STORY}", STORY).replace("Touches: none\n", "Touches: none\nLimits: none\n")
        self.put(file, said)
        out = self.step(next_line(out))
        out = self.step(self.first("--wish"))
        said = form(f"{REQUEST} {STORY} Use an underscore, not a hyphen. Do not push it.", STORY)
        said = said.replace("slugify joins the words with a hyphen", "slugify joins the words with an underscore, not a hyphen")
        self.put(file, said.replace("Touches: none\n", "Touches: none\nLimits: no push\n"))
        out = self.step(next_line(out))
        write(self.repo, "slug.py", CODE.replace("'-'", "'_'"))
        write(self.repo, "tests/test_slug.py", TEST.replace("'a-b'", "'a_b'"))
        self.put(named(out, "shown.md"), "P1: tests/test_slug.py::test_words\n")
        last = self.finish(self.step(next_line(out)))
        self.assertIn("P1 changed during the run; before: slugify joins the words with a hyphen", last)
        self.assertIn(f'Read as background, not as a wish: "{STORY}".', last)
        self.assertIn("Not pushed, as you asked", last)
        self.assertFalse(any(line.startswith("git push") for line in self.typed), self.typed)


class Titles(LeanCase):
    """title() by the settings' commit subjects."""

    def conventional(self, request="Add a date filter to the export", changed=("export.py",)):
        write(os.path.dirname(self.ctx.settings), "engineering-loop.md", "- Commit subjects: conventional\n")
        self.points(request)
        self.record["facts"] = data.facts(files={"changed": list(changed), "unsaid": []})
        return lean_end.title(self.ctx)

    def test_without_the_setting_the_title_has_no_type(self):
        self.assertEqual(lean_end.title(self.ctx), "Add a date filter to the export")

    def test_a_new_thing_is_feat(self):
        self.assertEqual(self.conventional(), "feat: Add a date filter to the export")

    def test_a_fault_is_fix_and_an_error_message_alone_is_not(self):
        self.assertEqual(self.conventional("The export crashes on an empty file"),
                         "fix: The export crashes on an empty file")
        self.assertTrue(self.conventional("Show an error message for a bad date").startswith("feat: "))

    def test_only_documents_or_only_tests(self):
        self.assertTrue(self.conventional("Describe the date filter", ("README.md", "docs/a.md")).startswith("docs: "))
        self.assertTrue(self.conventional("Cover the date filter", ("tests/test_export.py",)).startswith("test: "))

    def test_a_type_the_person_wrote_is_kept_and_the_length_holds(self):
        self.assertEqual(self.conventional("chore: tidy the export"), "chore: tidy the export")
        self.assertLessEqual(len(self.conventional("Add " + "a very long wish " * 9)), 68)


if __name__ == "__main__":
    unittest.main()
