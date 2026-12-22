import unittest

from slug import slugify


class DigitTests(unittest.TestCase):
    def test_digits_are_kept(self):
        self.assertEqual(slugify("Top 10"), "top-10")
