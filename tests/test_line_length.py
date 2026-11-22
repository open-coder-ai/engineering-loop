"""Tests that no line of the plugin's scripts or the build tools is wider than 120 columns."""
import glob
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIMIT = 120


class LineLength(unittest.TestCase):
    """Every line of the scripts and tools fits in the column limit."""

    def test_no_line_of_the_scripts_or_tools_is_over_120_columns(self):
        names = sorted(glob.glob(os.path.join(ROOT, "plugins", "engineering-loop", "scripts", "*.py"))
                       + glob.glob(os.path.join(ROOT, "tools", "*.py")))
        self.assertTrue(names)
        wide = []
        for name in names:
            with open(name, encoding="utf-8") as handle:
                wide += [f"{os.path.relpath(name, ROOT)}:{number} ({len(line.rstrip(chr(10)))})"
                         for number, line in enumerate(handle, 1) if len(line.rstrip("\n")) > LIMIT]
        self.assertEqual(wide, [])
