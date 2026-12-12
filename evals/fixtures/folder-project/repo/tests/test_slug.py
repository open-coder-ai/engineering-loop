import unittest

from slug import slug


class SlugTest(unittest.TestCase):
    def test_hyphen(self):
        self.assertEqual(slug("Hello World"), "hello-world")
