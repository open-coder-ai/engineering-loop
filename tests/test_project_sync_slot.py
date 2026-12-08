"""Tests for project_sync.merge on a layout-2 split: each run keeps its own session, and the one slot is never stale."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_sync  # noqa: E402


def status(runs=None, session=None, **more):
    """Return a layout-2 status ("ended" is its mark) with the given runs and slot."""
    return {"items": {}, "totals": {}, "ended": [], "runs": runs or {}, "session": session, **more}


class SessionSlot(unittest.TestCase):
    """merge() under two processes: a run's session record is its own; the slot is derived from the live runs."""

    def test_a_run_keeps_the_session_it_made_when_its_process_holds_another_ones_in_the_slot(self):
        """Process a took b's session into its slot at an earlier merge; a's run must still name a's own session."""
        base = status()
        mine = status({"a": {"pid": 1, "session": {"pid": 11}}}, session={"pid": 22})
        disk = status({"b": {"pid": 2, "session": {"pid": 22}}}, session={"pid": 22})
        out = project_sync.merge(base, mine, disk, {"a"})
        self.assertEqual(out["runs"]["a"]["session"], {"pid": 11})
        self.assertEqual(out["runs"]["b"]["session"], {"pid": 22})

    def test_no_session_is_left_in_the_slot_once_no_run_holds_it(self):
        """b's session ended and cleared its run; a's merge must not keep b's dead session as the slot."""
        base = status({"b": {"pid": 2, "session": {"pid": 33}}}, session={"pid": 33})
        mine = status({"b": {"pid": 2, "session": None}}, session=None)
        disk = status({"b": {"pid": 2, "session": {"pid": 44}}}, session={"pid": 44})
        out = project_sync.merge(base, mine, disk, {"b"})
        self.assertIsNone(out["session"])

    def test_the_slot_names_a_live_run_while_one_holds_a_session(self):
        """With a's session live, the slot is a session some run holds."""
        base = status()
        mine = status({"a": {"pid": 1, "session": {"pid": 11}}}, session={"pid": 11})
        disk = status({"b": {"pid": 2, "session": None}}, session=None)
        out = project_sync.merge(base, mine, disk, {"a"})
        self.assertEqual(out["session"], {"pid": 11})

    def test_layout_1_is_left_as_it_was(self):
        """No "ended" key: the old rules (a run takes the process's slot) still apply."""
        base = {"items": {}, "totals": {}, "runs": {}, "session": None}
        mine = {"items": {}, "totals": {}, "runs": {"a": {"pid": 1}}, "session": {"pid": 11}}
        disk = {"items": {}, "totals": {}, "runs": {}, "session": None}
        out = project_sync.merge(base, mine, disk, {"a"})
        self.assertEqual(out["runs"]["a"]["session"], {"pid": 11})


if __name__ == "__main__":
    unittest.main()
