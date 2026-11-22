"""Tests for csvtotals as it is today."""
import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from csvtotals import read_rows  # noqa: E402
from csvtotals.__main__ import main  # noqa: E402


class ReadRows(unittest.TestCase):
    """Splitting a text into header and rows."""

    def test_the_first_line_is_the_header(self):
        self.assertEqual(read_rows("a,b\n1,2\n"), (["a", "b"], [["1", "2"]]))

    def test_an_empty_text_has_nothing(self):
        self.assertEqual(read_rows(""), ([], []))


class CommandLine(unittest.TestCase):
    """The command as a person runs it."""

    def run_on(self, text):
        """Run the command on a file holding the text and return (exit status, output)."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "data.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                status = main([path])
        return status, out.getvalue()

    def test_prints_the_number_of_data_rows(self):
        self.assertEqual(self.run_on("a\n1\n2\n"), (0, "rows: 2\n"))

    def test_missing_file_exits_1(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["/no/such/file.csv"]), 1)
        self.assertIn("cannot read", err.getvalue())


if __name__ == "__main__":
    unittest.main()
