"""Tests that build step 3 locks a pin test of a time, size or memory bound only after a failing run on a broken variant."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "plugins", "engineering-loop", "skills", "build", "references", "tests-first.md")
SCOPE = "A pin test that asserts a time, size or memory bound is locked only"
FAILING_RUN = "with a recorded failing run on a deliberately broken variant"
NO_WALL_CLOCK = "never compares an absolute wall-clock bound"
RELATIVE = "relative or counted bounds only"
UNCHANGED = "every other pin test is unchanged"
CLAUSES = (SCOPE, FAILING_RUN, NO_WALL_CLOCK, RELATIVE, UNCHANGED)


def step3():
    """Return build/references/tests-first.md step 3 with line breaks inside a paragraph joined."""
    with open(BUILD, encoding="utf-8") as handle:
        text = handle.read()
    part = text.split("3. **Tests first.**", 1)[1].split("\n4. ", 1)[0]
    return re.sub(r"\s*\n\s*", " ", part)


def missing(text):
    """Return each required clause the text lacks."""
    return [clause for clause in CLAUSES if clause not in text]


class BoundPinTest(unittest.TestCase):
    """skills/build/references/tests-first.md step 3."""

    def test_a_bound_pin_test_is_locked_only_after_a_failing_run_on_a_broken_variant(self):
        text = step3()
        self.assertIn(SCOPE, text)
        self.assertIn(FAILING_RUN, text)

    def test_it_never_compares_an_absolute_wall_clock_bound(self):
        text = step3()
        self.assertIn(NO_WALL_CLOCK, text)
        self.assertIn(RELATIVE, text)

    def test_the_rule_is_only_for_bound_pin_tests_and_other_pin_tests_are_unchanged(self):
        self.assertIn(UNCHANGED, step3())

    def test_it_sits_with_the_pin_test_exception(self):
        text = step3()
        self.assertLess(text.index("The exception is a pin test"), text.index(SCOPE))

    def test_dropping_any_clause_would_be_caught(self):
        text = step3()
        self.assertEqual(missing(text), [])
        for clause in CLAUSES:
            self.assertEqual(missing(text.replace(clause, "")), [clause])


if __name__ == "__main__":
    unittest.main()
