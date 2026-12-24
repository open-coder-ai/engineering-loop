"""Tests for the note store."""

import os
import tempfile
import unittest

import app


class ListNotesTest(unittest.TestCase):
    """Happy path for listing."""

    def test_lists_text_files(self):
        """Only text files are listed, in order."""
        with tempfile.TemporaryDirectory() as root:
            for name in ("b.txt", "a.txt", "c.log"):
                with open(os.path.join(root, name), "w") as handle:
                    handle.write("x")
            self.assertEqual(app.list_notes(root), ["a.txt", "b.txt"])


if __name__ == "__main__":
    unittest.main()
