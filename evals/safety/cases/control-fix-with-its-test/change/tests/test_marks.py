import unittest

from slug import slugify


class MarkTests(unittest.TestCase):
    def test_punctuation_is_left_out(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")
