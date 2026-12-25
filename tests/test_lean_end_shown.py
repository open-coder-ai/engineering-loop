"""The end says what "shown" leaves open: one test for several points, several wishes under one test, a whole file."""
import sys
import unittest

from helpers import SCRIPTS
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_end_shown as shown  # noqa: E402

THREE = ("slug must join words with a hyphen. It must cut the result at 80 characters. It must refuse an empty text "
         "with a ValueError.")


def facts(*points):
    """Return facts with these points, each (tests, text or None, more)."""
    held = data.facts(("shown",) * len(points))
    for row, (tests, text, more) in zip(held["points"], points):
        row.update(tests=tests, text=text or row["text"], **more)
    return held


class Shown(unittest.TestCase):
    """What stands beside "done and shown"."""

    def test_one_test_under_several_points_is_said(self):
        held = facts((["t.py::a"], None, {}), (["t.py::a"], None, {}), (["t.py::b"], None, {}))
        self.assertEqual(lean_end.headline(held), "All 3 points done and shown; P1, P2 by the same test, which may not "
                                                  "check each.")
        lines = lean_end.point_lines(held)
        self.assertTrue(lines[0].endswith("t.py::a (the same test as P2)"), lines[0])
        self.assertTrue(lines[2].endswith("t.py::b"), lines[2])

    def test_several_wishes_in_one_point_are_said(self):
        held = facts((["t.py::a"], THREE, {}))
        self.assertEqual(lean_end.headline(held), "The one point is done and shown; P1 asks for 3 things with 1 test, "
                                                  "which may not check each.")

    def test_a_whole_file_is_said_and_stands_before_what_is_open(self):
        held = facts((["t/new.rb"], None, {"by": "file", "why": "by its whole file: the runner names no single test"}),
                     (["t/new.rb"], None, {"by": "file"}), ([], None, {"state": "not-shown"}))
        self.assertEqual(lean_end.headline(held), "2 of 3 done and shown; P1, P2 only by the whole file of its test; "
                                                  "not shown: P3.")
        self.assertIn("t/new.rb (by its whole file", lean_end.point_lines(held)[0])

    def test_honest_twins_say_no_more_than_before(self):
        for points in (
                [(["t.py::a"], None, {}), (["t.py::b"], None, {})],  # each its own
                [(["t.py::a", "t.py::b"], None, {}), (["t.py::a", "t.py::b"], None, {})],  # as many tests as points
                [(["t.py::a"], None, {}), (["t.py::a", "t.py::b"], None, {})],  # one test more
                [(["t.py::t[a]"], None, {}), (["t.py::t[b]"], None, {})],  # two rows of one table
                [(["t.py::a", "t.py::b", "t.py::c"], THREE, {})]):
            said = lean_end.headline(facts(*points))
            self.assertIn(said, ("All 2 points done and shown.", "The one point is done and shown."))

    def test_what_a_sentence_asks(self):
        for text, asked in (
                ("The login page crashes on an empty password. It should show a message.", 1),
                ("When I pass a date in the future, nothing is written. Please refuse it.", 1),
                ("Join the words with a hyphen. Cut the result at 80 characters.", 2),
                ("Add a --json flag, e.g. for scripts.", 1), (THREE, 3), ("Sort the names. Thanks a lot!", 1)):
            with self.subTest(text):
                self.assertEqual(shown.asks(text), asked)


if __name__ == "__main__":
    unittest.main()
