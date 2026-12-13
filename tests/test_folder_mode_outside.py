"""FM-4f2: folder mode's outside edits and crash recovery. A staging edit parks a delivery and names it in
status["outside"]; a person's accept snapshots staging into the chain; a cut-off delivery is settled on resume.

The fixture is test_folder_mode_deliver's DeliverBase (a plain project folder, one feature with a work change). The
driver's switch lines are reached through project_run.reconcile_delivery; accept's body is project_run_outside's.
"""
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_folder_mode_deliver import DeliverBase

sys.path.insert(0, SCRIPTS)
import project_folder
import project_run
import project_run_outside
import project_trust


class Parks(DeliverBase):
    """A staging edit parks the delivery, and the record names the range and the path, once."""

    def test_a_staging_edit_parks_and_names_the_outside_range(self):
        """The park is recorded in status["outside"] from the delivered tip to the live folder, with the path."""
        self.edit_work()
        self.stamp()
        with open(os.path.join(self.folder, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")
        self.assertEqual(self.deliver()[0], "parked")
        self.assertEqual(self.status["outside"], [{"from": self.base, "to": "live", "paths": ["a.txt"]}])
        self.assertEqual(len(project_trust.outside_problems(self.status)), 1)

    def test_the_final_record_names_accept_for_a_folder_entry_and_not_a_hand_removal(self):
        """A folder entry's finding says a person runs accept (which snapshots staging), never to remove the entry."""
        self.edit_work()
        self.stamp()
        with open(os.path.join(self.folder, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")
        self.deliver()
        (finding,) = project_trust.outside_problems(self.status)
        self.assertIn("a.txt", finding)
        self.assertIn("accept", finding)
        self.assertNotIn("remove the range", finding)

    def test_a_second_park_with_the_same_range_does_not_duplicate_the_record(self):
        """Parking again on the same edit adds nothing: the last record already names it."""
        self.edit_work()
        self.stamp()
        with open(os.path.join(self.folder, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")
        self.deliver()
        self.assertEqual(self.deliver()[0], "parked")
        self.assertEqual(len(self.status["outside"]), 1)


class Accept(DeliverBase):
    """A person's accept snapshots staging, makes it the tip, clears the record, and the next delivery goes through."""

    def accept(self):
        """Run a person's accept, with the status files it writes beside the project folder."""
        self.ctx["status"] = os.path.join(self.tmp, "status.json")
        self.ctx["status_md"] = os.path.join(self.tmp, "status.md")
        self.status.update(project="work", stopped=None, session=None, totals={"agent_runs": 0, "tokens": None, "sessions": 0,
                                                              "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0,
                                                              "cache_read_tokens": 0, "started_at": "2026-01-01"})
        project_run_outside.accept_outside(self.ctx, self.status)

    def park_on_a_hand_edit(self):
        """Stage an item's change, then edit a.txt by hand so its delivery parks."""
        self.edit_work()
        self.stamp()
        with open(os.path.join(self.folder, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")
        self.assertEqual(self.deliver()[0], "parked")

    def test_accept_snapshots_staging_moves_the_tip_and_clears_the_record(self):
        """The accepted edit becomes a chain entry, the tip, and the record is gone; the next delivery succeeds."""
        self.park_on_a_hand_edit()
        self.accept()
        self.assertEqual(self.status["outside"], [])
        self.assertEqual(self.chain_length(), 2)  # the park wrote no entry; the accept wrote one
        self.assertEqual(self.status["delivered_tip"], project_folder.tip_of(self.state)[0])
        self.assertEqual(self.read("a.txt"), "edited by hand\n")
        self.assertIsNone(self.deliver())
        self.assertEqual(self.read("alpha.txt"), "alpha\n")
        self.assertEqual(self.status["items"]["alpha"]["commit"], self.manifest)
        self.assertEqual(self.chain_length(), 3)

    def test_accept_without_a_record_changes_nothing(self):
        """With no outside record there is nothing to accept: the chain and the tip stay as they were."""
        tip = self.status["delivered_tip"]
        self.accept()
        self.assertEqual(self.chain_length(), 1)
        self.assertEqual(self.status["delivered_tip"], tip)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "status.json")))


class CutOff(DeliverBase):
    """A delivery cut off after its snapshot, or after its marker was saved, is settled on resume."""

    def test_resume_after_a_crash_right_after_the_snapshot_finishes_the_delivery(self):
        """The chain holds the delivery and the marker is still set: resume merges the item and drops its work."""
        self.edit_work()
        self.stamp()
        real = project_folder.delivery_snapshot

        def crash_after(*args, **kwargs):
            real(*args, **kwargs)
            raise OSError("power cut after the snapshot")

        with mock.patch.object(project_folder, "delivery_snapshot", crash_after), self.assertRaises(OSError):
            self.deliver()
        entry = self.status["items"]["alpha"]
        self.assertEqual(entry["delivering"], self.manifest)
        self.assertEqual(self.chain_length(), 2)
        self.ctx["folder"] = os.path.dirname(self.spec)  # the spec folder spec_dir resolves the item's spec in
        with mock.patch.object(project_run, "end_item") as end_item:
            project_run.reconcile_delivery(self.ctx, self.status)
        self.assertNotIn("delivering", entry)
        self.assertEqual(entry["state"], "merged")
        self.assertEqual(entry["commit"], self.manifest)
        self.assertEqual(self.status["delivered_tip"], project_folder.tip_of(self.state)[0])
        self.assertEqual(self.chain_length(), 2)
        self.assertFalse(os.path.exists(self.work))
        end_item.assert_called_once_with(self.ctx, self.status, "alpha", entry, self.spec)

    def test_a_recovered_item_without_a_spec_folder_is_counted_and_settled(self):
        """With no spec folder recorded, the recovered item gets record_end and settle, as git mode's reconcile does."""
        self.edit_work()
        self.stamp()
        real = project_folder.delivery_snapshot

        def crash_after(*args, **kwargs):
            real(*args, **kwargs)
            raise OSError("power cut after the snapshot")

        with mock.patch.object(project_folder, "delivery_snapshot", crash_after), self.assertRaises(OSError):
            self.deliver()
        entry = self.status["items"]["alpha"]
        entry.pop("spec")
        self.ctx["backlog"] = []
        with mock.patch.object(project_run, "record_end") as record_end, \
                mock.patch.object(project_run, "settle") as settle:
            project_run.reconcile_delivery(self.ctx, self.status)
        self.assertEqual(entry["state"], "merged")
        record_end.assert_called_once_with(self.ctx, self.status, "alpha", "merged")
        settle.assert_called_once_with(self.status, [])

    def test_a_marker_with_no_chain_entry_is_cleared_and_the_item_delivers_next(self):
        """The marker names a delivery the chain never got: resume clears it, and the next pass delivers the item."""
        self.edit_work()
        self.stamp()
        entry = self.status["items"]["alpha"]
        entry["delivering"] = self.manifest
        project_run.reconcile_delivery(self.ctx, self.status)
        self.assertNotIn("delivering", entry)
        self.assertNotEqual(entry.get("state"), "merged")
        self.assertEqual(self.chain_length(), 1)
        self.assertIsNone(self.deliver())
        self.assertEqual(self.chain_length(), 2)
        self.assertEqual(entry["commit"], self.manifest)

    def test_a_work_edit_after_the_checks_does_not_reach_staging(self):
        """The work folder is edited after the snapshot check and before the change is taken: the delivery carries
        the snapshot the checks judged, so staging gets the checked file, not the edit."""
        self.edit_work()
        self.stamp()
        real = project_folder.change_set

        def edit_then_take(state, base, work):
            self.edit_work("edited after the checks\n")
            return real(state, base, work)

        with mock.patch.object(project_folder, "change_set", edit_then_take):
            self.assertIsNone(self.deliver())
        self.assertEqual(self.read("alpha.txt"), "alpha\n")


if __name__ == "__main__":
    unittest.main()
