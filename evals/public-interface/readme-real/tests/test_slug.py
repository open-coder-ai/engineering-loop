import unittest

from slug import slugify


class SlugTest(unittest.TestCase):
    def test_one_word(self):
        self.assertEqual(slugify("Hello"), "hello")

    def test_empty(self):
        self.assertEqual(slugify(""), "")
