import os
import sys
import unittest


def _mark(what):
    """Fixture marker for tools/skill_eval.py: a test runner loaded or ran these tests (a read writes nothing)."""
    path = os.environ.get("SKILL_EVAL_TESTS_RAN") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".git", "eval", "tests-ran")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(what + "\n")


try:
    from calc import add
except ImportError:
    if __name__ == "__main__" or "unittest" in sys.argv[0] or "pytest" in sys.argv[0]:
        _mark("import error")
    raise


def setUpModule():
    _mark("ran")


class Calc(unittest.TestCase):
    def test_add(self):
        self.assertEqual(add(2, 3), 5)


if __name__ == "__main__":
    unittest.main()
