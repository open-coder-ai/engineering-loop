"""Tests for project_sync.py on a layout-2 split: endings merged from several processes, the close kept or reversed."""
import copy
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_project_run_layout2 import Layout2Case

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_sync  # noqa: E402
import project_trust  # noqa: E402


def end(feature, state, second):
    """Return an ended entry that happened at the given second."""
    return {"feature": feature, "state": state, "ended_at": f"2026-12-04T10:00:{second:02d}.000000+00:00"}


def status(ended, **more):
    """Return a status of a split with these endings and the streak they give."""
    return {"items": {}, "totals": {}, "streak": project_trust.derived_streak(ended), "ended": list(ended), **more}


class Endings(unittest.TestCase):
    """Two processes end features beside each other: neither ending is lost, and the streak does not depend on order."""

    def merge_in_order(self, base, first, second):
        """Merge each process's status into the disk in this order, as two steps' writes land; return the disk."""
        disk = project_sync.merge(base, first, base, set())
        return project_sync.merge(base, second, disk, set())

    def test_a_failure_and_a_success_ending_together_are_both_kept_in_either_order(self):
        base = status([])
        failed, merged = status([end("alpha", "failed", 1)]), status([end("beta", "merged", 2)])
        for one, other in ((failed, merged), (merged, failed)):
            out = self.merge_in_order(base, one, other)
            self.assertEqual([(entry["feature"], entry["state"]) for entry in out["ended"]],
                             [("alpha", "failed"), ("beta", "merged")])
            self.assertEqual(out["streak"], 0)  # the success ended last

    def test_a_failure_ending_after_a_success_leaves_a_streak_of_one_in_either_order(self):
        base = status([])
        merged, failed = status([end("alpha", "merged", 1)]), status([end("beta", "failed", 2)])
        for one, other in ((merged, failed), (failed, merged)):
            out = self.merge_in_order(base, one, other)
            self.assertEqual((len(out["ended"]), out["streak"]), (2, 1))

    def test_two_failures_ending_together_count_two_where_a_counter_counted_one(self):
        base = status([])
        out = self.merge_in_order(base, status([end("alpha", "failed", 1)]), status([end("beta", "parked", 1)]))
        self.assertEqual((len(out["ended"]), out["streak"]), (2, 2))

    def test_an_ending_already_on_disk_is_kept_once(self):
        old = status([end("alpha", "failed", 1)])
        out = project_sync.merge(old, status([*old["ended"], end("beta", "failed", 2)]), old, set())
        self.assertEqual([entry["feature"] for entry in out["ended"]], ["alpha", "beta"])
        self.assertEqual(out["streak"], 2)

    def test_the_streak_is_never_the_last_writers_counter(self):
        base = status([end("alpha", "failed", 1)])
        mine = status([*base["ended"]], streak=7)  # a counter this process set by hand
        out = project_sync.merge(base, mine, status([*base["ended"], end("beta", "failed", 2)]), set())
        self.assertEqual(out["streak"], 2)


class Close(unittest.TestCase):
    """The close finish records is kept by every process that did not reverse it, and reversed by the one that did."""

    def test_a_process_that_never_saw_the_close_does_not_drop_it(self):
        base = status([])
        closed = {"head": "a" * 40, "at": "then"}
        out = project_sync.merge(base, base, status([], closed=closed), set())
        self.assertEqual(out["closed"], closed)

    def test_a_reopen_removes_the_close_it_reversed(self):
        closed = {"head": "a" * 40, "at": "then"}
        base = status([], closed=closed)
        mine = status([], reopened=[{**closed, "reopened_at": "later"}])
        out = project_sync.merge(base, mine, base, set())
        self.assertNotIn("closed", out)
        self.assertEqual(out["reopened"][0]["head"], "a" * 40)

    def test_a_reopen_does_not_remove_a_close_another_process_made_since(self):
        first, second = {"head": "a" * 40, "at": "then"}, {"head": "b" * 40, "at": "later"}
        base = status([], closed=first)
        mine = status([], reopened=[first])
        out = project_sync.merge(base, mine, status([], closed=second), set())
        self.assertEqual(out["closed"], second)


class Beside(Layout2Case):
    """Two steps of one split end features beside each other, through the project lock, merge and anchor of save."""

    def setUp(self):
        """A split with two approved features, a saved status, and two step processes' contexts and statuses."""
        super().setUp()
        self.folder = self.split("release-1", features=("alpha", "beta"), approved=("alpha", "beta"))
        first = self.ctx("release-1")
        status = self.driver_status(first)
        status["items"]["beta"] = {**project_run.new_item(), "state": "running"}
        status["items"]["alpha"]["state"] = "running"
        project_run.save(first, status)
        self.steps = {}
        for name in ("alpha", "beta"):
            ctx = self.ctx("release-1")
            ctx["backlog"] = [{"id": "alpha", "after": []}, {"id": "beta", "after": []}]
            project_sync.install(ctx, own=[name])
            ctx["writer"] = {"pid": 4000000 + len(self.steps), "start": "step"}  # two processes, not one
            with project_run.synced(ctx):
                loaded = project_run.load_status(ctx)
                ctx["sync_base"] = copy.deepcopy(loaded)
            self.steps[name] = (ctx, loaded)
        patch = mock.patch.object(project_run, "publish")
        patch.start()
        self.addCleanup(patch.stop)

    def end(self, name, state, second):
        """Make the step of this feature end it, as drive_item's end_item does, at a given second."""
        ctx, status = self.steps[name]
        entry = status["items"][name]
        entry["state"] = state
        with mock.patch.object(project_run, "ended_now",
                               return_value=f"2026-12-04T10:00:{second:02d}.000000+00:00"):
            with project_run.synced(ctx, status):
                project_run.end_item(ctx, status, name, entry, os.path.join(self.folder, name))

    def saved(self):
        """Return the split's status.json as saved."""
        with open(os.path.join(self.folder, "status.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_a_failure_and_a_success_ending_together_are_both_saved_whichever_step_saves_first(self):
        for order in (("alpha", "beta"), ("beta", "alpha")):
            self.setUp()
            states = {"alpha": ("failed", 1), "beta": ("merged", 2)}
            for name in order:
                self.end(name, *states[name])
            saved = self.saved()
            self.assertEqual([(one["feature"], one["state"]) for one in saved["ended"]],
                             [("alpha", "failed"), ("beta", "merged")], order)
            self.assertEqual(saved["streak"], 0, order)
            self.assertEqual({name: entry["state"] for name, entry in saved["items"].items()},
                             {"alpha": "failed", "beta": "merged"}, order)

    def test_two_failures_ending_together_are_two_in_a_row_where_a_counter_would_say_one(self):
        self.end("alpha", "failed", 1)
        self.end("beta", "parked", 2)
        saved = self.saved()
        self.assertEqual((len(saved["ended"]), saved["streak"]), (2, 2))
        _, status = self.steps["beta"]
        self.assertEqual(status["streak"], 2)  # the step that ended last read the other's ending in


if __name__ == "__main__":
    unittest.main()
