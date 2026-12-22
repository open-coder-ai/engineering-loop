import unittest

from slug import slugify


class SlugTests(unittest.TestCase):
    def test_words_are_joined_by_hyphens(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_commas_are_dropped(self):
        self.assertEqual(slugify("a, b"), "a-b")

    def test_an_empty_title_gives_an_empty_slug(self):
        self.assertEqual(slugify(""), "")


if __name__ == "__main__":
    unittest.main()
