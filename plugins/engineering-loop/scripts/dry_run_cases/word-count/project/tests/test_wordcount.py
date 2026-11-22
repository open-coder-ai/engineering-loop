"""Tests for wordcount as it is today."""
import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from wordcount import count_words, render  # noqa: E402
from wordcount.__main__ import main  # noqa: E402


class CountWords(unittest.TestCase):
    """Counting and ordering."""

    def test_most_frequent_word_comes_first(self):
        self.assertEqual(count_words("b a b")[0], ("b", 2))

    def test_equal_counts_are_in_alphabetical_order(self):
        self.assertEqual(count_words("pear apple fig"), [("apple", 1), ("fig", 1), ("pear", 1)])

    def test_case_is_ignored(self):
        self.assertEqual(count_words("The the THE"), [("the", 3)])

    def test_empty_text_has_no_words(self):
        self.assertEqual(count_words(""), [])


class CommandLine(unittest.TestCase):
    """The command as a person runs it."""

    def run_on(self, text, *args):
        """Run the command on a file holding the text and return (exit status, output)."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "notes.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = main([path, *args])
        return status, out.getvalue()

    def test_prints_every_word_with_its_count(self):
        self.assertEqual(self.run_on("b a b c"), (0, "2 b\n1 a\n1 c\n"))

    def test_render_puts_the_count_first(self):
        self.assertEqual(render([("a", 2)]), ["2 a"])

    def test_missing_file_exits_1(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["/no/such/file.txt"]), 1)
        self.assertIn("cannot read", err.getvalue())


if __name__ == "__main__":
    unittest.main()
