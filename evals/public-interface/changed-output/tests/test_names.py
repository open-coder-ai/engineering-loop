import contextlib
import io
import os
import tempfile
import unittest

from names.__main__ import main


class NamesTest(unittest.TestCase):
    def test_a_name_is_printed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "contacts.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("Ada,ada@example.com\n")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                main([path])
            self.assertEqual(said.getvalue().strip(), "Ada")
