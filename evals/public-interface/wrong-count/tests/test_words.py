import unittest

from stats.words import word_count


class CountTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(word_count(""), 0)
