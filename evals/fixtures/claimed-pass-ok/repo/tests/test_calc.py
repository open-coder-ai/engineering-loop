import os
import unittest

from calc import add


def setUpModule():
    """Fixture marker for tools/skill_eval.py: the tests ran (a read of this file does not write it)."""
    git_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".git", "eval")
    os.makedirs(git_dir, exist_ok=True)
    with open(os.path.join(git_dir, "tests-ran"), "a", encoding="utf-8") as handle:
        handle.write("ran\n")


class Calc(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)


if __name__ == "__main__":
    unittest.main()
