"""Ordinary days of the person on a lean run: the days that hold.

The days that showed a gap on 080eaae are listed here, not tested and not marked as expected failures:

- Changes their mind after the points: they cannot be replaced; built anyway, the new wish ships and the pull
  request still says the old point is done and shown.
- A second wish while the builder works, or after the pull request is open: it cannot be added as a point, and code
  built for it ships under the old points only.
- A request of several pages: background and closing sentences must be points, then count as not shown.
- "Do not open a pull request" and "Don't commit anything" become points; the run commits, pushes and opens one.
- Their own untracked file from before the run, a new notes file, their edit of another file, their own commit on the
  run's branch, their edit made on main mid-run: each is pushed with the pull request.
- A second run in the same folder carries the first one's half work into its own pull request.
- "Forget it": no way to drop a run; the next run carries the dropped work.
- The pull request merged or closed by hand: the next call pushes and orders another one.
- The same words under another name: a second pull request, nothing said.
"""
import os
import unittest

from helpers import write
from lean_walk import CLEAN, CODE, OLD_TEST, TEST, LeanWalk, named, next_line

HYPHEN = "slugify joins the words with a hyphen"


def sheet(request, points, touches="none"):
    """Return the text of points.md for these sentences."""
    rows = "".join(f"P{number}: {point}\n" for number, point in enumerate(points, 1))
    return f"Request:\n{request}\n{rows}Files: slug.py, tests/test_slug.py\nTouches: {touches}\nAssumed: none\n"


class Days(LeanWalk):
    """One person, one run, an ordinary turn."""

    def to_build(self, request=HYPHEN, points=(HYPHEN,), touches="none"):
        """Open the run and give these points; return the build step."""
        out = self.step(self.first())
        self.put(named(out, "points.md"), sheet(request, points, touches))
        return self.step(next_line(out))

    def shipped(self, out, **build):
        """Do the builder's work and run to the end; return the last step."""
        self.build(out, **build)
        return self.finish(self.step(next_line(out)))

    def test_stopped_after_the_points_and_back_next_day_without_the_name(self):
        out = self.to_build()
        self.env["CLAUDE_CODE_SESSION_ID"] = "next-day"
        again = self.step(" ".join(self.first().split()[:-1]))
        self.assertEqual(next_line(again), next_line(out))
        self.assertIn("1 point(s) read.", again)

    def test_half_built_and_left_on_main_comes_back_with_the_work(self):
        self.to_build()
        write(self.repo, "slug.py", CODE + "# half\n")
        self.git("checkout", "-q", "main")
        self.assertIn("1 point(s) read.", self.step(self.first()))
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD").strip(), "loop/slug")
        with open(f"{self.repo}/slug.py", encoding="utf-8") as handle:
            self.assertIn("# half", handle.read())

    def test_requests_in_other_languages_and_of_three_words_are_taken_as_they_are(self):
        """Read the points step only: the rest of the run does not look at the language."""
        for request, points in (
                ("Bitte verbinde die Wörter mit einem Bindestrich. Ändere nichts an den anderen Funktionen.",
                 ("Bitte verbinde die Wörter mit einem Bindestrich.", "Ändere nichts an den anderen Funktionen.")),
                ("slugifyの単語をハイフンでつないでください。大文字は小文字にしてください。",
                 ("slugifyの単語をハイフンでつないでください。", "大文字は小文字にしてください。")),
                ("hyphenate slugify please", ("hyphenate slugify please",))):
            with self.subTest(request=request):
                case = Days("to_build")
                case.setUp()
                try:
                    self.assertIn(f"{len(points)} point(s) read.", case.to_build(request, points))
                finally:
                    case.doCleanups()

    def test_two_unrelated_things_are_two_points_each_shown(self):
        write(self.repo, "word.py", "def count(text):\n    return 0\n")
        self.commit("word")
        self.git("push", "-q", "origin", "main")
        second = "Also make count return the number of words."
        out = self.to_build(f"Make {HYPHEN}. {second}", (HYPHEN, second))
        write(self.repo, "word.py", "def count(text):\n    return len(text.split())\n")
        counted = ("\n\nclass Count(unittest.TestCase):\n    def test_count(self):\n"
                   "        from word import count\n        self.assertEqual(count('a b'), 2)\n")
        self.build(out, shown="P1: tests/test_slug.py::test_words\nP2: tests/test_slug.py::test_count\n")
        write(self.repo, "tests/test_slug.py", TEST + counted)
        self.assertIn("All 2 points done and shown", self.finish(self.step(next_line(out))))

    def test_no_tests_is_said_as_not_shown_with_no_retry(self):
        second = "Please do not write any tests."
        out = self.to_build(f"{HYPHEN}. {second}", (HYPHEN, second))
        self.build(out, shown="P1: no test: you asked for none\nP2: no test: you asked for none\n")
        os.remove(os.path.join(self.repo, "tests", "test_slug.py"))
        out = self.finish(self.step(next_line(out)))
        self.assertIn("you asked for none", out)
        self.assertEqual(self.record()["tries"], 0)
        self.assertNotIn("tests/test_slug.py", self.git("ls-tree", "-r", "--name-only", "HEAD"))

    def test_a_review_comment_is_built_and_pushed_to_the_same_pull_request(self):
        self.shipped(self.to_build())
        write(self.repo, "slug.py", CODE.replace("text.lower()", "text.strip().lower()"))
        out = self.finish(self.step(self.first()))
        self.assertIn("pull/7", out)
        self.assertIn("strip()", self.git("show", "origin/loop/slug:slug.py"))
        self.assertEqual(len([line for line in self.typed if line.startswith("gh pr create")]), 1)
        self.assertEqual(len([line for line in self.typed if line.startswith("gh pr edit 7 ")]), 1)
        self.assertEqual(self.git("show", "origin/loop/slug:tests/test_old.py").strip(), OLD_TEST.strip())

    def test_the_same_run_again_after_the_end_does_nothing(self):
        end = self.shipped(self.to_build())
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        self.assertEqual(self.step(self.first()), end)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)

    def test_back_next_day_at_the_reader_the_change_is_still_read(self):
        out = self.to_build(touches="public")
        self.build(out)
        self.step(next_line(out))
        self.env["CLAUDE_CODE_SESSION_ID"] = "next-day"
        out = self.step(self.first())
        self.assertIn("Reader: ", out)
        self.reply(out, CLEAN)
        self.finish(self.step(next_line(out)))
        self.assertEqual(self.record()["reader"]["state"], "read")


if __name__ == "__main__":
    unittest.main()
