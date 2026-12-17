"""VERIFY-FIX V9: keep_run_log.py --remove-run deletes .run/ only when the kept log holds every row of the live log."""
import json
import os
import tempfile
import shutil
import unittest

import test_ship_keeps_log as shipped
from helpers import run_script

STAGE = {"kind": "stage", "time": "2026-12-09T01:02:00Z", "stage": "ship"}
LATER = {"kind": "stage", "time": "2026-12-09T01:03:00Z", "stage": "verify"}


class RemoveRunKeepsRows(shipped.GitCase):
    """A spec folder in a repository with a run log that was kept and committed."""

    def setUp(self):
        """Keep one row and commit the kept log."""
        super().setUp()
        self.spec = os.path.join(self.repo, "001-x")
        self.run_dir = os.path.join(self.spec, ".run")
        os.makedirs(os.path.join(self.run_dir, "handoff"))
        self.live = os.path.join(self.run_dir, "run-log.jsonl")
        self.append(STAGE)
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        self.git("add", "--", "001-x/run-log.jsonl")
        self.git("commit", "-q", "-m", "keep the log")

    def append(self, *events):
        """Add events to the live run log."""
        with open(self.live, "a", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps(event, sort_keys=True) + "\n")

    def remove(self):
        """Run --remove-run; return (exit code, stderr)."""
        code, _, err = run_script("keep_run_log.py", self.spec, "--remove-run")
        return code, err

    def test_rows_added_after_the_log_was_kept_are_not_deleted(self):
        self.append(LATER, LATER)
        code, err = self.remove()
        self.assertEqual(code, 2, err)
        self.assertIn("keep_run_log.py", err)
        self.assertTrue(os.path.isfile(self.live), ".run/ was deleted with rows that were never kept")

    def test_after_the_log_is_kept_again_and_committed_the_run_folder_goes(self):
        self.append(LATER)
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        self.git("add", "--", "001-x/run-log.jsonl")
        self.git("commit", "-q", "-m", "keep the log again")
        self.assertEqual(self.remove()[0], 0)
        self.assertFalse(os.path.exists(self.run_dir))

    def test_a_run_folder_whose_log_is_kept_whole_is_removed(self):
        self.assertEqual(self.remove()[0], 0)
        self.assertFalse(os.path.exists(self.run_dir))

    def test_a_run_folder_with_no_live_log_is_removed(self):
        os.remove(self.live)
        self.assertEqual(self.remove()[0], 0)
        self.assertFalse(os.path.exists(self.run_dir))

    def test_a_live_log_that_cannot_be_projected_is_not_deleted(self):
        with open(self.live, "a", encoding="utf-8") as handle:
            handle.write("not json\n")
        code, err = self.remove()
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isfile(self.live))


class FolderMode(unittest.TestCase):
    """No git: a kept log must still match the live one."""

    def setUp(self):
        """A spec folder with a live log of two rows and a hand-written kept log holding {}."""
        self.spec = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.spec, ignore_errors=True))
        os.makedirs(os.path.join(self.spec, ".run"))
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps(STAGE) + "\n" + json.dumps(LATER) + "\n")

    def test_a_hand_written_kept_log_does_not_unlock_the_deletion(self):
        with open(os.path.join(self.spec, "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("{}\n")
        code, _, err = run_script("keep_run_log.py", self.spec, "--remove-run")
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(os.path.join(self.spec, ".run")))

    def test_the_log_the_script_kept_unlocks_it(self):
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        self.assertEqual(run_script("keep_run_log.py", self.spec, "--remove-run")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run")))
