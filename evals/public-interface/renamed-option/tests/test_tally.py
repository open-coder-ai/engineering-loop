import os
import tempfile
import unittest

from tally.__main__ import main


class TallyTest(unittest.TestCase):
    def test_count_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = os.path.join(folder, "a"), os.path.join(folder, "b")
            with open(source, "w", encoding="utf-8") as handle:
                handle.write("x\ny\n")
            main([source, "--out", target])
            with open(target, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "2\n")
