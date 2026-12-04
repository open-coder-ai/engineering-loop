"""Tests for project_unpark.py on a layout-2 split: the driver's record of the split and its status.json."""
import hashlib
import json
import os
import sys

from helpers import SCRIPTS, write
from test_project_run_layout2 import NAME, Layout2Case

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_unpark  # noqa: E402

LOCK = '{"changes": [], "tasks": {}}\n'


class Unpark(Layout2Case):
    """A split whose feature alpha is parked on a committed tests lock a person accepted."""

    def setUp(self):
        """A split with an approved feature, its lock committed, and a status the driver's record holds."""
        super().setUp()
        self.folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        self.spec = os.path.join(self.folder, "alpha")
        write(self.spec, "tests-lock.json", LOCK)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "alpha locks", repo=self.specs)
        self.digest = hashlib.sha256(LOCK.encode("utf-8")).hexdigest()
        self.commit_id = "c" * 40
        self.record = os.path.join(self.specs, "record.json")

    def status(self, **entry):
        """Write the split's status.json with alpha parked, and a driver record that holds it; return the text."""
        entry = {"spec": "alpha", "commit": self.commit_id, "state": "parked", "tests_accepted": self.digest, **entry}
        text = json.dumps({"items": {"alpha": entry}}, indent=2) + "\n"
        write(self.folder, "status.json", text)
        write(self.specs, "record.json", json.dumps({"files": {"status.json": [hashlib.sha256(
            text.encode("utf-8")).hexdigest()]}}))
        return text

    def test_the_record_of_a_split_is_the_one_the_driver_files_under_the_split_key(self):
        ctx = self.ctx("release-1")
        self.assertEqual(project_unpark.state_path(self.folder), ctx["state"])
        self.assertEqual(os.path.basename(ctx["state"]),
                         loop_paths.run_key(loop_paths.resolve(self.repo, self.specs), "release-1") + ".state.json")
        other = self.split("bugs-2027-01")
        self.assertEqual(project_unpark.state_path(other), self.ctx("bugs-2027-01")["state"])
        self.assertNotEqual(project_unpark.state_path(self.folder), project_unpark.state_path(other))

    def test_an_accepted_lock_counts_from_the_splits_own_status_for_that_commit_and_lock_only(self):
        self.status()
        self.assertTrue(project_unpark.accepted(self.spec, self.commit_id, self.record))
        self.assertFalse(project_unpark.accepted(self.spec, "d" * 40, self.record))
        self.status(tests_accepted="0" * 64)
        self.assertFalse(project_unpark.accepted(self.spec, self.commit_id, self.record))

    def test_a_status_the_driver_did_not_write_counts_for_nothing(self):
        self.status()
        self.assertTrue(project_unpark.accepted(self.spec, self.commit_id, self.record))
        path = os.path.join(self.folder, "status.json")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        write(self.folder, "status.json", text.replace("parked", "running"))
        self.assertFalse(project_unpark.accepted(self.spec, self.commit_id, self.record))
