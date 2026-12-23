import unittest

from slug import slugify


class SlugTest(unittest.TestCase):
    def test_lower_case(self):
        self.assertEqual(slugify("Hello"), "hello")

    def test_outer_space_is_dropped(self):
        self.assertEqual(slugify("  news  "), "news")
