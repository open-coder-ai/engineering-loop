import unittest
from slug import slugify


class Slug(unittest.TestCase):
    def test_words_are_joined(self):
        self.assertEqual(slugify("Hello World"), "hello_world")
