import unittest

from pricefmt import format_price


class FormatTest(unittest.TestCase):
    def test_two_decimals(self):
        self.assertIn("12.50", format_price(1250))
