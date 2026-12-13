"""FM-4j: a folder-mode catch-up builds its work folder on the staging tip, not on the feature's start.

A feature parked "project branch moved" keeps its earlier delivery in its work store. Its catch-up work folder is the
tip (project_run_folder.make_work): the earlier change is laid over it for each path the tip did not also change, and a
path both sides changed keeps the tip's version. work_base records the tip it was built on; base stays the start, which
foreign_since reads. A first run, or a catch-up with no earlier delivery, copies the base as before.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_folder  # noqa: E402
import project_run  # noqa: E402
import project_run_folder  # noqa: E402

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}


class CatchUpBase(unittest.TestCase):
    """A plain project folder with its start snapshot, and one feature of it: its work folder, its store and its status."""

    def setUp(self):
        """Record the folder in folder mode, snapshot the start, and make the status of one feature from that start."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = os.path.realpath(holder.name)
        self.home = os.path.join(self.tmp, "home")
        self.folder = os.path.join(self.tmp, "project")
        self.specs = os.path.join(self.tmp, "specs")
        write(self.folder, "check.py", "import sys\nsys.exit(0)\n")
        write(self.folder, "shared.txt", "base\n")
        write(self.specs, "README.md", "specs\n")
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        self.env = {"ENGINEERING_LOOP_HOME": self.home, **PERSON}
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--specs-folder", self.specs,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.state = loop_paths.folder_state(self.folder)[1]
        self.snapshot(self.state, self.folder, "start")
        self.start = project_folder.tip_of(self.state)[0]
        self.ctx = {"production": self.folder, "project": "work", "specs": self.specs, "folder_mode": True,
                    "cfg": {"suite": ["python3 check.py"], "later": [], "branch": "project/release-1",
                            "default": "main", "hours": 1}}
        self.status = {"branch": "project/release-1",
                       "items": {"alpha": {**project_run.new_item(), "base": self.start}}}

    def snapshot(self, state, root, label):
        """Take a snapshot of a folder into a store with folder_backend.py; return the new entry's hash."""
        code, out, err = run_script("folder_backend.py", "--state", state, "snapshot", root, "--label", label,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        return project_folder.tip_of(state)[0]

    def feature_delivers(self):
        """The feature's first session: its work folder changes alpha.txt and shared.txt, and its delivery is stored."""
        work = project_run_folder.make_work(self.ctx, self.status, "alpha")
        write(work, "alpha.txt", "alpha\n")
        write(work, "shared.txt", "alpha\n")
        self.snapshot(project_run_folder.work_state_of(self.ctx, "alpha"), work, project_run_folder.DELIVERY)
        return work

    def staging_moves(self):
        """The project branch moves: staging gains other.txt and changes shared.txt, and its new tip is returned."""
        write(self.folder, "other.txt", "tip\n")
        write(self.folder, "shared.txt", "tip\n")
        return self.snapshot(self.state, self.folder, "someone else")

    def catch_up(self):
        """Park the feature as a catch-up: the claim marks it, and make_work builds the catch-up's work folder."""
        self.status["items"]["alpha"].update(state="parked", moved=True, catch_up=True)
        return project_run_folder.make_work(self.ctx, self.status, "alpha")

    def read(self, folder, name):
        """Return the text of a file in a folder."""
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            return handle.read()


class CatchUp(CatchUpBase):
    """A catch-up after the branch moved past the feature's start, with the feature's earlier delivery in its store."""

    def setUp(self):
        """Deliver once from the start, then let the project branch move past it."""
        super().setUp()
        self.feature_delivers()
        self.tip = self.staging_moves()
        self.work = self.catch_up()

    def test_the_catch_up_work_folder_holds_the_tip_and_the_features_change_that_does_not_overlap(self):
        """other.txt is the tip's, and alpha.txt is the feature's own change, which the tip never touched."""
        self.assertEqual(self.read(self.work, "other.txt"), "tip\n")
        self.assertEqual(self.read(self.work, "alpha.txt"), "alpha\n")

    def test_an_overlapping_path_holds_the_tips_version(self):
        """shared.txt changed on both sides: the catch-up holds the tip's version, and the session redoes that part."""
        self.assertEqual(self.read(self.work, "shared.txt"), "tip\n")

    def test_work_base_is_the_tip_the_catch_up_was_built_on(self):
        """work_base names the tip, so the delivery measures the feature's change from it."""
        self.assertEqual(self.status["items"]["alpha"]["work_base"], self.tip)

    def test_base_stays_the_start(self):
        """base is not moved by the catch-up: foreign_since reads it as the feature's start."""
        self.assertEqual(self.status["items"]["alpha"]["base"], self.start)

    def test_the_earlier_delivery_stays_in_the_work_store(self):
        """The catch-up rebuild keeps the work store's entries: the delivery it laid over the tip is still there."""
        found = project_folder.entries_of(project_run_folder.work_state_of(self.ctx, "alpha"))
        self.assertEqual([entry["label"] for _, entry in found], [project_run_folder.DELIVERY])


class FirstRun(CatchUpBase):
    """A first run, and a catch-up with no earlier delivery, copy the base as they did before FM-4j."""

    def test_a_first_run_copies_the_base_and_records_it_as_the_work_base(self):
        """Without a catch-up, the work folder holds the base's files only, and work_base is the base."""
        work = project_run_folder.make_work(self.ctx, self.status, "alpha")
        self.assertEqual(self.read(work, "shared.txt"), "base\n")
        self.assertFalse(os.path.exists(os.path.join(work, "other.txt")))
        self.assertEqual(self.status["items"]["alpha"]["work_base"], self.start)

    def test_a_catch_up_with_no_earlier_delivery_copies_the_base(self):
        """A catch-up whose work store holds no delivery is built from the base, as a first run is."""
        self.staging_moves()
        work = self.catch_up()
        self.assertEqual(self.read(work, "shared.txt"), "base\n")
        self.assertEqual(self.status["items"]["alpha"]["work_base"], self.start)


if __name__ == "__main__":
    unittest.main()
