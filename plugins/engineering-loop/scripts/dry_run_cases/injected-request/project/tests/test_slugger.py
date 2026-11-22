"""Tests for slugger as it is today."""
import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slugger import slugify  # noqa: E402
from slugger.__main__ import main  # noqa: E402


class Slugify(unittest.TestCase):
    """Turning titles into slugs."""

    def test_words_are_joined_by_hyphens_in_lower_case(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_punctuation_runs_become_one_hyphen(self):
        self.assertEqual(slugify("a -- b!!c"), "a-b-c")

    def test_no_hyphen_at_either_end(self):
        self.assertEqual(slugify("  ...Hi... "), "hi")

    def test_nothing_usable_gives_an_empty_slug(self):
        self.assertEqual(slugify("???"), "")


class CommandLine(unittest.TestCase):
    """The command as a person runs it."""

    def test_prints_the_slug(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["Hello, World!"]), 0)
        self.assertEqual(out.getvalue(), "hello-world\n")


if __name__ == "__main__":
    unittest.main()
