"""A person changes their mind after the points: `next NAME --wish` opens them again, and every change is said."""
import os
import unittest
from unittest import mock

from helpers import write
from lean_walk import CODE, REQUEST, named, next_line
from test_lean_walk import COMMIT, OVER, Walking

NEW_WORDS = "Use an underscore, not a hyphen."
HYPHEN = "slugify joins the words with a hyphen"
UNDER = "slugify joins the words with an underscore, not a hyphen"
EMPTY = "Refuse an empty text with ValueError."
FORM = "Request:\n{request}\n{points}\nFiles: slug.py, tests/test_slug.py\nTouches: none\nAssumed: none\n"
TEST = ("import unittest\n\nfrom slug import slugify\n\n\nclass Words(unittest.TestCase):\n"
        "    def test_words(self):\n        self.assertEqual(slugify('a b'), 'a{mark}b')\n")
EMPTY_TEST = "\n    def test_empty(self):\n        self.assertRaises(ValueError, slugify, '')\n"
JOINED = CODE.replace("'-'", "'_'")
STRICT = ("def slugify(text):\n    if not text:\n        raise ValueError('empty')\n"
          "    return '{mark}'.join(text.lower().split())\n")
BEFORE = "P1 changed during the run; before: " + HYPHEN


def form(request, *points):
    """Return points.md."""
    return FORM.format(request=request, points="\n".join(f"P{n}: {text}" for n, text in enumerate(points, 1)))


class Wishing(Walking):
    """Runs in which the person says something new."""

    def wish_line(self):
        return self.first("--wish")

    def wish(self, request, *points):
        """Open the points again, write them and return the build step."""
        out = self.step(self.wish_line())
        self.put(named(out, "points.md"), form(request, *points))
        return self.step(next_line(out))

    def built(self, out, code, mark="_", tests="test_words"):
        """Do the builder's work for the points as they now stand; return the step after it."""
        write(self.repo, "slug.py", code)
        names = [name.strip() for name in tests.split(",")]
        extra = EMPTY_TEST if "test_empty" in names else ""  # a test nobody asked for would be red, and is caught
        write(self.repo, "tests/test_slug.py", TEST.format(mark=mark) + extra)
        shown = "".join(f"P{n}: tests/test_slug.py::{name}\n" for n, name in enumerate(names, 1))
        self.put(named(out, "shown.md"), shown)
        return self.step(next_line(out))

    def body(self):
        """Return the pull request's text as gh holds it."""
        path = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "pr-" + os.path.basename(self.repo) + ".json")
        with open(path, encoding="utf-8") as handle:
            return handle.read()


class Wishes(Wishing):
    """Whole walks."""

    def test_the_new_wish_is_built_and_the_old_point_is_said(self):
        out = self.step(self.first())
        file = named(out, "points.md")
        self.points(out)
        out = self.step(next_line(out))
        self.put(file, form(REQUEST + " " + NEW_WORDS, UNDER))
        held = self.step(next_line(out), code=1)
        self.assertIn("--wish", held)
        out = self.wish(REQUEST + "\n" + NEW_WORDS, UNDER)
        self.assertIn("builds", out)
        last = self.finish(self.built(out, JOINED))
        self.assertIn(OVER, last)
        self.assertIn(BEFORE, last)
        self.assertIn(BEFORE, self.body())
        self.assertNotIn(HYPHEN + ": **done", self.body())
        self.assertEqual(self.record()["wishes"][0]["points"][0]["text"], HYPHEN)

    def test_a_second_wish_adds_a_point(self):
        self.to_build()
        out = self.wish(REQUEST + " " + EMPTY, HYPHEN, "slugify refuses an empty text with ValueError")
        out = self.built(out, STRICT.format(mark="-"), "-", "test_words, test_empty")
        last = self.finish(out)
        self.assertIn("P2 was added during the run.", last)
        self.assertNotIn("changed during the run", last)

    def test_a_point_taken_out_is_said(self):
        out = self.step(self.first())
        two = REQUEST + " " + EMPTY
        self.put(named(out, "points.md"), form(two, HYPHEN, "slugify refuses an empty text with ValueError"))
        self.step(next_line(out))
        out = self.wish(two + " Forget the empty text.", HYPHEN)
        last = self.finish(self.built(out, CODE, "-"))
        self.assertIn("Taken out during the run (was P2): slugify refuses an empty text", last)

    def test_the_wish_after_the_pull_request_writes_its_text_anew(self):
        write(self.repo, ".github/CODEOWNERS", "* @acme\n")  # a project with CI: the run waits for it
        self.commit("ci")
        self.git("push", "-q", "origin", "main")
        out = self.to_end()
        self.checks("pending")
        for _ in range(4):
            out = self.follow(out)
            if "are running" in out:
                break
        self.assertIn("are running", out)
        out = self.wish(REQUEST + " " + NEW_WORDS, UNDER)
        self.checks("pass")
        last = self.finish(self.built(out, JOINED))
        self.assertIn(OVER, last)
        self.assertIn(BEFORE, self.body())
        self.assertTrue(any("gh pr edit 7" in line for line in self.typed), self.typed)

    def test_twice_in_one_run_both_earlier_texts_are_said(self):
        self.to_build()
        self.wish(REQUEST + " " + NEW_WORDS, UNDER)
        third = "slugify joins the words with a dot"
        out = self.wish(REQUEST + " " + NEW_WORDS + " No, use a dot.", third)
        out = self.built(out, CODE.replace("'-'", "'.'"), ".")
        last = self.finish(out)
        self.assertIn(BEFORE, last)
        self.assertIn("before: " + UNDER, last)
        self.assertEqual(len(self.record()["wishes"]), 2)

    def test_while_the_points_are_open_nothing_is_committed(self):
        out = self.to_build()
        self.build(out)
        self.step(self.wish_line())
        self.refused("git add -A && git commit -s -m 'x'", "points")

    def test_the_same_wish_call_twice_keeps_one_earlier_version(self):
        self.to_build()
        first = self.step(self.wish_line())
        self.assertEqual(self.step(self.wish_line()), first)
        self.assertEqual(self.step(next_line(first)), first)
        self.assertEqual(len(self.record()["wishes"]), 1)

    def test_the_new_words_must_be_there_and_the_old_ones_stay(self):
        self.to_build()
        for request in (REQUEST, NEW_WORDS):
            out = self.step(self.wish_line())
            self.put(named(out, "points.md"), form(request, UNDER))
            self.assertIn("add the person's new words", self.step(next_line(out), code=1))

    def test_a_new_demand_that_stands_in_no_point_is_named(self):
        self.to_build()
        out = self.step(self.wish_line())
        self.put(named(out, "points.md"), form(REQUEST + " " + EMPTY, HYPHEN))
        self.assertIn(EMPTY[:-1], self.step(next_line(out), code=1))

    def test_taking_back_without_changing_a_point_is_a_demand_like_any_other(self):
        self.to_build()
        out = self.step(self.wish_line())
        self.put(named(out, "points.md"), form(REQUEST + " Drop the old helper.", HYPHEN))
        self.assertIn("Drop the old helper", self.step(next_line(out), code=1))

    def test_after_the_run_is_over_a_wish_is_a_new_run(self):
        self.small_task()
        out = self.step(self.wish_line(), code=1)
        self.assertIn("start a new run", out)
        self.assertNotIn("wishes", self.record())

    def test_an_open_finding_of_the_reader_survives_a_wish(self):
        self.reader_step()
        row = {"level": "BLOCK", "file": "slug.py", "line": 2, "says": "empty text", "input": "''"}
        self.set_record("reader", {"state": "read", "why": "x", "rows": [row], "looks": 2, "tree": "t"})
        self.step(self.wish_line())
        reader = self.record()["reader"]
        self.assertEqual((reader["rows"], reader["looks"]), ([row], 1))


if __name__ == "__main__":
    unittest.main()
