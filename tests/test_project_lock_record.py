"""Tests that the driver records the hash of the project tests lock it commits and stops on a change made elsewhere."""
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS
from test_project_lock import TEST_B, ProjectCase

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402


class LockRecord(ProjectCase):
    """add_to_project_lock records the lock it committed; check_state and the next add judge it like status.json."""

    def setUp(self):
        """Commit W001's lock in the specs repo and make a driver context with a state record outside it."""
        super().setUp()
        self.save("locks")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.ctx = {"specs": self.specs, "folder": self.project, "status": os.path.join(self.project_dir, "status.json"),
                    "status_md": os.path.join(self.project_dir, "status.md"),
                    "state": os.path.join(home.name, "x.state.json"), "sessions_dir": os.path.join(home.name, "s")}

    def recorded(self):
        """Return the driver's record of file hashes."""
        with open(self.ctx["state"], encoding="utf-8") as handle:
            return json.load(handle)["files"]

    def test_the_driver_records_the_hash_of_the_lock_it_committed(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        self.assertEqual(self.recorded()["tests-lock.json"], [project_run.sha256(self.lock_file)])
        self.assertEqual(self.git("status", "--porcelain", "--", self.lock_file, repo=self.specs), "")
        project_run.check_state(self.ctx)

    def test_a_lock_edited_outside_the_driver_stops_the_driver_and_the_copy_is_kept(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with open(self.lock_file, "w", encoding="utf-8") as handle:
            handle.write('{"items": {}}\n')  # an item session drops every earlier item's locked tests
        with self.assertRaises(project_run.StateChanged) as caught:
            project_run.check_state(self.ctx)
        self.assertEqual(caught.exception.reason, "tests-lock.json changed outside the driver")
        self.assertTrue(os.path.isfile(os.path.join(self.ctx["sessions_dir"], "changed-tests-lock.json")))

    def test_the_next_add_refuses_to_commit_a_lock_changed_outside_the_driver(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        second = self.item("002-b", "W002", TEST_B)
        os.remove(self.lock_file)
        with self.assertRaises(project_run.StateChanged):
            project_run.add_to_project_lock(self.ctx, second, "002-b")
        self.assertFalse(os.path.exists(self.lock_file))

    def test_a_save_of_the_status_files_keeps_the_lock_record(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        status = {"project": "demo", "branch": "project/demo", "items": {"W001": project_run.new_item()},
                  "totals": {"agent_runs": 0, "tokens": None, "started_at": "t", "sessions": 0}, "stopped": None,
                  "session": None, "incomplete": False, "final_pr": None, "streak": 0, "repair": None}
        project_run.save(self.ctx, status)
        self.assertEqual(sorted(self.recorded()), ["status.json", "status.md", "tests-lock.json"])
        with open(self.lock_file, "a", encoding="utf-8") as handle:
            handle.write(" ")
        with self.assertRaises(project_run.StateChanged):
            project_run.save(self.ctx, status)

    def test_a_replacing_record_accepts_the_files_as_they_are(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with open(self.lock_file, "a", encoding="utf-8") as handle:
            handle.write(" ")
        files = {name: [project_run.sha256(path)] for name, path in project_run.tracked(self.ctx)
                 if os.path.exists(path)}
        project_run.record_state(self.ctx, files, replace=True)
        project_run.check_state(self.ctx)


if __name__ == "__main__":
    unittest.main()
