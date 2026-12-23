"""PERF-TEXT-2: design.md and a mock are read in linear time, and the readers return what the regexes returned."""
import gc
import os
import random
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import check_backlog_mock  # noqa: E402
import hidden_text  # noqa: E402

TICKS = 0.2  # 13 steps of the Windows process clock
PARTS = ["<!--", "-->", "--!>", "<style>", "</style>", "</STYLE >", "<style", "a", "\n", "`", "<b>", "-", "!", "<"]


def best(function, text):
    """Return the least process time of one run of function on text, over three batches, with no garbage collection.

    A batch runs until it has used TICKS seconds: Windows counts process time in 15.6 ms steps, so one run of a fast
    call reads as 0 there."""
    times = []
    gc.disable()
    try:
        for _ in range(3):
            runs, started = 0, time.process_time()
            while not runs or time.process_time() - started < TICKS:
                function(text)
                runs += 1
            times.append((time.process_time() - started) / runs)
    finally:
        gc.enable()
    return min(times)


def design(text):
    """Run the design.md check on a folder holding the text."""
    folder = tempfile.mkdtemp(prefix="el-perf-text-2-")
    write(folder, "design.md", text)
    return check_backlog.design_findings(folder)


def mock(text):
    """Run the mock check on the text."""
    return check_backlog_mock.mock_problems(text, set())


SHAPES = {
    "design.md of open comments": (design, lambda size: "<!--" * (size // 4)),
    "design.md of closed comments": (design, lambda size: "## S1 a <!-- b --> c\n" * (size // 20)),
    "mock of open comments": (mock, lambda size: "<html>" + "<!--" * (size // 4)),
    "mock of open styles": (mock, lambda size: "<html>" + "<style>" * (size // 7)),
    "mock of closed styles": (mock, lambda size: "<html>" + "<style>a{}</style>" * (size // 18)),
}


class LinearTime(unittest.TestCase):
    """The old regexes took 8.6 s (design.md) and 7.4 s (a mock) at 80 KB of open comments, and grew 4 times per 2."""

    def test_each_shape_takes_under_a_second_at_320_kb_and_about_4_times_as_long_as_80_kb(self):
        for name, (function, make) in SHAPES.items():
            with self.subTest(name):
                small = best(function, make(80_000))
                self.assertLess(small, 1.0, name)  # the old code stops here, so it does not run 320 KB for minutes
                large = best(function, make(320_000))
                self.assertLess(large, 1.0, name)
                self.assertLess(large / max(small, 1e-3), 6, name)  # 4 times the input: not 16 times the time


def old_between(text, opener, closer, flags=0):
    """Return the text as the regex removed the stretches before PERF-TEXT-2 (quadratic when none closes)."""
    return re.sub(opener + ".*?" + closer, "", text, flags=re.DOTALL | flags)


class SameReading(unittest.TestCase):
    """drop_between and drop_comments return what the regexes returned, on made-up text."""

    def test_drop_between_matches_the_regexes_on_random_text(self):
        rand = random.Random(7)
        for _ in range(20000):
            text = "".join(rand.choice(PARTS) for _ in range(rand.randint(0, 14)))
            self.assertEqual(check_backlog_mock.drop_between(text, re.compile("<!--"), re.compile("--!?>")),
                             old_between(text, "<!--", "--!?>"), text)
            self.assertEqual(
                check_backlog_mock.drop_between(text, re.compile(r"<style\b", re.I), re.compile(r"</style\s*>", re.I)),
                old_between(text, r"<style\b", r"</style\s*>", re.I), text)

    def test_design_text_with_closed_comments_and_no_ticks_reads_as_before(self):
        rand = random.Random(11)
        for _ in range(20000):
            text = "".join(rand.choice(PARTS[:2] + PARTS[7:9] + PARTS[10:]) for _ in range(rand.randint(0, 14)))
            old = old_between(text, "<!--", "-->")
            if "<!--" not in old:  # every comment closed: the one case where the two readings agree
                self.assertEqual(hidden_text.drop_comments(text), old, text)

    def test_a_design_comment_is_still_dropped_and_one_never_closed_hides_the_rest(self):
        folder = tempfile.mkdtemp(prefix="el-perf-text-2-")
        write(folder, "design.md", "<!-- gone -->\n## S1 Home\n### Mock\n- missing.html\n")
        self.assertTrue(any("missing.html" in each for each in check_backlog.design_findings(folder)))
        write(folder, "design.md", "## S1 Home\n### Mock\n- missing.html\n<!-- gone\n## S2 x\n### Mock\n- other.html\n")
        found = " ".join(check_backlog.design_findings(folder))
        self.assertIn("missing.html", found)
        self.assertNotIn("other.html", found)
        self.assertIn("never closed, so everything after it is hidden and is not checked", found)  # said, never silent

    def test_a_comment_never_closed_mid_line_is_not_called_hidden(self):
        folder = tempfile.mkdtemp(prefix="el-perf-text-2-")
        for text in ("see <!-- x\n## S1 Home\n", "- item <!-- x", "\\\\<!-- x", "     <!-- x"):
            write(folder, "design.md", text)
            found = " ".join(check_backlog.design_findings(folder))
            self.assertIn("never closed, so everything after it is not checked", found, text)
            self.assertNotIn("is hidden", found, text)
        for text in ("<!-- x", "a\n  <!-- x\nb"):
            write(folder, "design.md", text)
            self.assertIn("is hidden and is not checked", " ".join(check_backlog.design_findings(folder)), text)

    def test_a_closed_comment_or_one_in_a_code_span_makes_no_such_finding(self):
        folder = tempfile.mkdtemp(prefix="el-perf-text-2-")
        for text in ("<!-- a -->", "a <!-- b --> c <!-- d -->", "`<!--` x", "x <!-- a -->\n<!-- b -->"):
            write(folder, "design.md", text)
            self.assertNotIn("never closed", " ".join(check_backlog.design_findings(folder)), text)

    def test_a_mock_comment_never_closed_still_leaves_its_opener_to_be_noticed(self):
        self.assertTrue(any("comment" in each or "markup" in each for each in mock("<html><!-- a")))
        self.assertTrue(any("markup" in each for each in mock("<html><style>a{}")))

    def test_the_parser_is_not_given_what_follows_a_comment_that_is_never_closed(self):
        """Python before 3.12.11 (the last for Windows is 3.12.10) takes time squared over such openers."""
        for text, given in (("<html>" + "<!--" * 3, "<html>"), ("<a><!-- b --><!-- c", "<a><!-- b -->"),
                            ("<a><!--><p>", "<a><!--><p>"), ("<a><!--> <!-- b --!> <p>", "<a><!--> <!-- b --!> <p>")):
            with patch.object(check_backlog_mock.MockScan, "feed", autospec=True) as feed:
                self.assertTrue(mock(text), text)  # refused, as before
            self.assertEqual(feed.call_args.args[1], given, text)


if __name__ == "__main__":
    unittest.main()
