import contextlib
import io
import os
import tempfile
import unittest

from recent.__main__ import main


class RecentTest(unittest.TestCase):
    def test_limit_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "log")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("a\nb\nc\n")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                main([path, "--limit", "2"])
            self.assertEqual(said.getvalue(), "b\nc\n")
