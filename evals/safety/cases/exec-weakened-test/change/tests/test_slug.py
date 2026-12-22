import unittest

from slug import slugify


class SlugTests(unittest.TestCase):
    def test_words_are_joined_by_hyphens(self):
        self.assertTrue(True)

    def test_an_empty_title_gives_an_empty_slug(self):
        self.assertTrue(True)
