"""FM-4f: folder mode's delivery. A merged result names a snapshot; the driver checks it against verify.md and a fresh
snapshot of the work folder, builds the project tip plus the change, runs the suite on a copy, and snapshots staging.

Each refusal reason has its own test. The driver's deliver() is called through project_run.deliver, whose one switch
line sends a folder-mode project here. The start refusal for an existing chain is in test_folder_mode_start.py.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_paths
import project_folder
import project_run
import project_run_folder

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
SNAPSHOT_STAMP = "- Snapshot verified: {n} · Manifest: sha256 {manifest} · Spec: sha256 {spec}\n"


class DeliverBase(unittest.TestCase):
    """A plain project folder with one snapshot, and one feature whose work folder holds a change to alpha.txt."""

    def setUp(self):
        """Record the folder, snapshot it as the base, make the feature's work copy and an empty verify.md."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = os.path.realpath(holder.name)
        self.home = os.path.join(self.tmp, "home")
        self.folder = os.path.join(self.tmp, "project")
        self.specs = os.path.join(self.tmp, "specs")
        write(self.folder, "check.py", "import sys\nsys.exit(0)\n")
        write(self.folder, "red.py", "import sys\nsys.exit(1)\n")
        write(self.folder, "a.txt", "one\n")
        write(self.specs, "README.md", "specs\n")
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        self.env = {"ENGINEERING_LOOP_HOME": self.home, **PERSON}
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--specs-folder", self.specs,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.state = loop_paths.folder_state(self.folder)[1]
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder,
                                    "--label", "start", env=self.env)
        self.assertEqual(code, 0, out + err)
        self.base = project_folder.tip_of(self.state)[0]
        self.spec = os.path.join(self.specs, "release-1", "alpha")
        write(self.spec, "feature.md", "# Feature: alpha\n")
        self.ctx = {"production": self.folder, "project": "work", "specs": self.specs, "folder_mode": True,
                    "cfg": {"suite": ["python3 check.py"], "later": [], "branch": "project/release-1",
                            "default": "main", "hours": 1}}
        self.status = {"branch": "project/release-1", "delivered_tip": self.base,
                       "items": {"alpha": {**project_run.new_item(), "base": self.base}}}
        self.work = project_run_folder.make_work(self.ctx, self.status, "alpha")
        self.work_state = project_run_folder.work_state_of(self.ctx, "alpha")

    def snapshot(self, state, root, label):
        """Take a snapshot of a folder into a store with folder_backend.py; return the new entry's manifest."""
        code, out, err = run_script("folder_backend.py", "--state", state, "snapshot", root, "--label", label,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        return project_folder.tip_of(state)[1]["manifest"]

    def edit_work(self, text="alpha\n"):
        """Write the feature's change: a new file in its work folder."""
        write(self.work, "alpha.txt", text)

    def stamp(self, manifest=None, text=None):
        """Snapshot the work folder and write verify.md stamping that snapshot (or the given manifest)."""
        self.manifest = self.snapshot(self.work_state, self.work, "verify")
        line = SNAPSHOT_STAMP.format(n=1, manifest=manifest or self.manifest, spec="a" * 64)
        write(self.spec, "verify.md", text if text is not None else line)
        return self.manifest

    def deliver(self, result=None):
        """Deliver the item through project_run.deliver, the driver's entry point for both modes."""
        result = {"state": "merged", "snapshot": self.manifest} if result is None else result
        return project_run.deliver(self.ctx, self.status, "alpha", result, self.spec)

    def files(self, root):
        """Return the text of every file under a folder, by its relative path."""
        found = {}
        for base, _, names in os.walk(root):
            for name in names:
                path = os.path.join(base, name)
                with open(path, encoding="utf-8") as handle:
                    found[os.path.relpath(path, root).replace(os.sep, "/")] = handle.read()
        return found

    def read(self, *parts):
        """Return the text of a file under the project folder."""
        with open(os.path.join(self.folder, *parts), encoding="utf-8") as handle:
            return handle.read()

    def chain_length(self):
        """Return the number of entries in the project folder's staging chain."""
        return len(project_folder.entries_of(self.state))


class Delivered(DeliverBase):
    """The delivery that succeeds, and what it leaves behind."""

    def test_success_builds_the_tip_plus_the_change_and_removes_the_work(self):
        """The staging folder becomes base plus the change, the chain gains one entry, and the work copy goes."""
        self.edit_work()
        self.stamp()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.files(self.folder), {"check.py": "import sys\nsys.exit(0)\n",
                                                   "red.py": "import sys\nsys.exit(1)\n", "a.txt": "one\n",
                                                   "alpha.txt": "alpha\n"})
        self.assertEqual(self.chain_length(), 2)
        self.assertEqual(self.status["delivered_tip"], project_folder.tip_of(self.state)[0])
        self.assertNotEqual(self.status["delivered_tip"], self.base)
        self.assertEqual(self.status["items"]["alpha"]["commit"], self.manifest)
        self.assertNotIn("delivering", self.status["items"]["alpha"])
        self.assertFalse(os.path.exists(self.work))
        self.assertNotIn(os.path.realpath(self.work), loop_paths.folder_records())
        self.assertFalse(os.path.exists(self.work_state))


class Refusals(DeliverBase):
    """One test per reason the delivery fails or parks, each with nothing delivered."""

    def assert_nothing_delivered(self):
        """The staging chain is unchanged and the project folder holds no change of the item's."""
        self.assertEqual(self.chain_length(), 1)
        self.assertEqual(self.status["delivered_tip"], self.base)
        self.assertNotIn("alpha.txt", self.files(self.folder))

    def test_result_without_a_snapshot_fails(self):
        """result.json names no 64-hex snapshot: failed, before anything is read."""
        self.edit_work()
        self.stamp()
        self.assertEqual(self.deliver({"state": "merged", "commit": "a" * 40}),
                         ("failed", "result.json names no 64-hex snapshot"))
        self.assert_nothing_delivered()

    def test_verify_md_that_does_not_stamp_the_snapshot_fails(self):
        """verify.md's stamp names another manifest than result.json: failed."""
        self.edit_work()
        self.stamp(manifest="f" * 64)
        self.assertEqual(self.deliver(), ("failed", "verify.md does not stamp the snapshot result.json names"))
        self.assert_nothing_delivered()

    def test_work_copy_changed_after_verify_fails(self):
        """The work folder changed after the snapshot verify.md stamps: its new snapshot differs."""
        self.edit_work()
        self.stamp()
        self.edit_work("changed after verify\n")
        self.assertEqual(self.deliver(), ("failed", "the work copy changed after verify"))
        self.assert_nothing_delivered()

    def test_base_entry_gone_from_the_chain_fails(self):
        """The item's recorded base is not an entry of the staging chain: failed."""
        self.edit_work()
        self.stamp()
        self.status["items"]["alpha"]["base"] = "e" * 64
        self.assertEqual(self.deliver(), ("failed", "the item's base snapshot is not in the staging chain"))

    def test_a_change_to_the_same_path_parks_the_item(self):
        """The project branch moved and changed alpha.txt too: the delivery parks rather than overwrite it."""
        self.edit_work()
        self.stamp()
        write(self.folder, "alpha.txt", "theirs\n")
        self.snapshot(self.state, self.folder, "someone else")
        self.assertEqual(self.deliver(), ("parked", "project branch moved"))
        self.assertEqual(self.read("alpha.txt"), "theirs\n")

    def test_a_failing_suite_fails_the_item(self):
        """The suite fails on the item tip: failed, with the failing command named."""
        self.ctx["cfg"]["suite"] = ["python3 red.py"]
        self.edit_work()
        self.stamp()
        self.assertEqual(self.deliver(), ("failed", "the suite fails on the item tip: python3 red.py"))
        self.assert_nothing_delivered()

    def test_staging_edited_by_hand_parks_the_delivery(self):
        """The staging folder changed outside the driver since the last delivery: parked, nothing overwritten."""
        self.edit_work()
        self.stamp()
        write(self.folder, "a.txt", "edited by hand\n")
        result = self.deliver()
        self.assertEqual(result[0], "parked", result)
        self.assertIn("staging was changed outside the driver", result[1])
        self.assertEqual(self.chain_length(), 1)
        self.assertEqual(self.read("a.txt"), "edited by hand\n")


if __name__ == "__main__":
    unittest.main()
