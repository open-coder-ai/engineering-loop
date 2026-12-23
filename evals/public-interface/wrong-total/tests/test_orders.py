import unittest

from shop.orders import order_total


class TotalTest(unittest.TestCase):
    def test_one_of_each(self):
        self.assertEqual(order_total([{"price": 200, "quantity": 1}, {"price": 50, "quantity": 1}]), 250)
