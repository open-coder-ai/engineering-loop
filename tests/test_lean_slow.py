"""Text a run reads is data: no pattern of the lean loop may take long on a long repeat of one thing.

Each test reads a short repeat first: a pattern that blows up fails there, instead of hanging on the long one.
"""
import re
import sys
import time
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import lean_end_claims  # noqa: E402
import lean_facts_red  # noqa: E402
import lean_points  # noqa: E402

SECONDS = 1.0


class Repeats(unittest.TestCase):
    """Each read ends within a second."""

    def quick(self, read, text, small):
        for count in (small, 5000):
            said = text(count)
            began = time.monotonic()
            read(said)
            self.assertLess(time.monotonic() - began, SECONDS, count)

    def test_backslashes_in_the_name_of_a_one_line_test(self):
        self.quick(lean_facts_red.HEADER.match, lambda count: "test('" + "\\a" * count + "x", 26)

    def test_spaces_in_a_request(self):
        self.quick(lambda said: re.split(lean_points.SPLIT, said), lambda count: "Do a" + " " * count + "thing.", 1500)

    def test_one_long_word_in_a_last_message(self):
        self.quick(lambda said: lean_end_claims.NAME.sub("X", said), lambda count: "a-" * count, 4000)


if __name__ == "__main__":
    unittest.main()
