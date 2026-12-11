"""The package imports."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tally  # noqa: E402


class Smoke(unittest.TestCase):
    """The package is there."""

    def test_the_package_imports(self):
        self.assertTrue(tally.__doc__)
