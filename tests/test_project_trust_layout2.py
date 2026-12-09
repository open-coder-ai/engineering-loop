"""Tests for project_trust.py on a layout-2 split: the streak derived from the ended list, and the anchored marks."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_trust  # noqa: E402


def end(feature, state, second):
    """Return an ended entry that happened at the given second."""
    return {"feature": feature, "state": state, "ended_at": f"2026-12-04T10:00:{second:02d}.000000+00:00"}


def status(ended, **more):
    """Return a layout-2 status the way save leaves it: the streak is the one the ended list gives."""
    return {"approval": "a" * 64, "totals": {"sessions": 1, "usd": 0.0, "started_at": "then"}, "items": {},
            "ended": list(ended), "streak": project_trust.derived_streak(ended), **more}


class Streak(unittest.TestCase):
    """The streak is the trailing run of failed or parked endings, in time order."""

    def test_it_counts_the_failed_and_parked_at_the_end_only(self):
        ended = [end("a", "failed", 1), end("b", "merged", 2), end("c", "failed", 3), end("d", "parked", 4)]
        self.assertEqual(project_trust.derived_streak(ended), 2)
        self.assertEqual(project_trust.derived_streak(ended[:2]), 0)
        self.assertEqual(project_trust.derived_streak([]), 0)

    def test_the_list_order_does_not_matter_only_the_times(self):
        ended = [end("a", "merged", 1), end("b", "failed", 2), end("c", "failed", 3)]
        self.assertEqual(project_trust.derived_streak(ended), project_trust.derived_streak(ended[::-1]))
        self.assertEqual(project_trust.derived_streak(ended), 2)

    def test_two_endings_at_one_instant_are_ordered_by_name_and_state_never_by_position(self):
        one, two = end("a", "failed", 1), end("a", "merged", 1)  # the same feature, failed and merged at one instant
        self.assertEqual(project_trust.derived_streak([one, two]), project_trust.derived_streak([two, one]))

    def test_a_malformed_list_is_not_well_formed(self):
        self.assertTrue(project_trust.ended_ok([end("a", "failed", 1)]))
        self.assertFalse(project_trust.ended_ok({"a": 1}))
        self.assertFalse(project_trust.ended_ok([{"feature": "a", "state": "failed"}]))
        self.assertFalse(project_trust.ended_ok([end("a", "failed", 1), "x"]))


class Anchor(unittest.TestCase):
    """A status read back must agree with what the driver recorded, the ended list and the close marks included."""

    def setUp(self):
        """A status with two endings, closed, and the anchor the driver saved for it."""
        self.status = status([end("a", "failed", 1), end("b", "failed", 2)], closed={"head": "h" * 40, "at": "then"})
        self.anchor = project_trust.anchor_of(self.status)

    def test_the_anchor_holds_the_ended_list_and_the_marks(self):
        self.assertEqual(self.anchor["ended"], self.status["ended"])
        self.assertEqual(self.anchor["closed"], self.status["closed"])
        self.assertIsNone(self.anchor["shipped"])
        self.assertIsNone(project_trust.anchor_problem(self.status, self.anchor))

    def test_a_streak_lowered_by_hand_is_found(self):
        self.status["streak"] = 0
        self.assertIn("its streak is not the one its ended list gives",
                      project_trust.anchor_problem(self.status, self.anchor))

    def test_a_failure_removed_from_the_list_is_found_even_when_the_streak_agrees(self):
        self.status["ended"].pop()
        self.status["streak"] = project_trust.derived_streak(self.status["ended"])
        self.assertIn("ended", project_trust.anchor_problem(self.status, self.anchor))

    def test_a_close_cleared_by_hand_is_found(self):
        self.status.pop("closed")
        self.assertIn("closed", project_trust.anchor_problem(self.status, self.anchor))

    def test_a_ship_added_by_hand_is_found(self):
        self.status["shipped"] = {"head": "h" * 40, "at": "now"}
        self.assertIn("shipped", project_trust.anchor_problem(self.status, self.anchor))

    def test_a_malformed_ended_list_is_found(self):
        self.status["ended"] = "none"
        self.assertIn("ended list", project_trust.anchor_problem(self.status, self.anchor))

    def test_a_layout_1_status_has_no_ended_list_and_needs_none(self):
        old = {"approval": "a" * 64, "totals": {"sessions": 1, "usd": 0.0, "started_at": "then"}, "items": {},
               "streak": 2}
        self.assertIsNone(project_trust.anchor_problem(old, project_trust.anchor_of(old)))
        legacy = {key: value for key, value in project_trust.anchor_of(old).items()
                  if key not in ("ended", "closed", "shipped")}  # a record written before these keys existed
        self.assertIsNone(project_trust.anchor_problem(old, legacy))


if __name__ == "__main__":
    unittest.main()
