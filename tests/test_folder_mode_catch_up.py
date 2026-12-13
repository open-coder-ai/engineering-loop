"""FM-4i: a folder-mode catch-up asks the staging chain, not git, whether the project branch holds a foreign entry.

project_run_outside.foreign_since reads a real snapshot chain (folder_backend writes it) and the status's outside
record: the first entry after the item's start, up to the tip, that the driver did not write; else "live" for an
unaccepted staging edit; else None. A start or tip the chain does not hold is the tip, as the git reading returns.
"""
import os
import shutil
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import folder_backend  # noqa: E402
import loop_paths  # noqa: E402
import project_folder  # noqa: E402
import project_run_outside  # noqa: E402

START = loop_paths.subject("status", what="started")
ZERO = "0" * 64


class Chain(unittest.TestCase):
    """A real chain in a temp folder: each snapshot writes the root's files under a label, as the driver does."""

    def setUp(self):
        """Make a state folder and a root folder with one file."""
        self.tmp = tempfile.mkdtemp(prefix="el-fm4i-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = os.path.join(self.tmp, "state")
        self.root = os.path.join(self.tmp, "root")
        os.makedirs(self.root)
        self.write("shared.txt", "base\n")

    def write(self, name, text):
        """Write a file under the root."""
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def snap(self, label):
        """Snapshot the root under label into the chain; return the new newest entry's hash."""
        project_folder.quietly(folder_backend.do_snapshot, state=self.state, root=self.root, label=label,
                               max_file_bytes=folder_backend.MAX_FILE_BYTES, max_entries=folder_backend.MAX_ENTRIES)
        return project_folder.tip_of(self.state)[0]

    def foreign(self, start, tip, status):
        """Return foreign_since for the chain."""
        return project_run_outside.foreign_since(self.state, status, start, tip)


class Driver(Chain):
    """A chain the driver wrote: the start, deliveries and accepted edits are the driver's own."""

    def test_a_driver_only_chain_after_start_is_not_foreign(self):
        """start, a delivery and an accepted outside change, with no open outside record: nothing is foreign."""
        start = self.snap(START)
        self.write("shared.txt", "alpha\n")
        self.snap("delivery")
        self.write("alpha.txt", "alpha\n")
        tip = self.snap("accepted outside change")
        self.assertIsNone(self.foreign(start, tip, {"outside": []}))

    def test_an_entry_before_the_start_is_not_counted(self):
        """A foreign entry older than the start is not after it, so it does not park the catch-up."""
        self.snap("hand edit")
        start = self.snap(START)
        self.write("shared.txt", "alpha\n")
        tip = self.snap("delivery")
        self.assertIsNone(self.foreign(start, tip, {"outside": []}))


class Foreign(Chain):
    """A chain entry no driver wrote, after the start, is the foreign commit the catch-up names."""

    def test_a_chain_entry_with_a_foreign_label_is_named(self):
        """start, a delivery, then an entry with a label the driver never writes: that entry's hash comes back."""
        start = self.snap(START)
        self.write("shared.txt", "alpha\n")
        self.snap("delivery")
        self.write("shared.txt", "edited\n")
        foreign = self.snap("hand edit")
        self.assertEqual(self.foreign(start, foreign, {"outside": []}), foreign)


class Live(Chain):
    """An unaccepted staging edit in the outside record is "live": the chain does not show it yet."""

    def test_a_pending_outside_entry_is_live(self):
        """A delivery parked on a staging edit: its outside record ends at the live folder, so the answer is "live"."""
        start = self.snap(START)
        self.write("shared.txt", "alpha\n")
        tip = self.snap("delivery")
        outside = [{"from": tip, "to": "live", "paths": ["alpha.txt"]}]
        self.assertEqual(self.foreign(start, tip, {"outside": outside}), "live")


class Unknown(Chain):
    """A start or tip the chain does not hold is not provably the driver's, so the tip comes back."""

    def test_a_start_not_in_the_chain_returns_the_tip(self):
        """A start that names no entry of this chain: the tip is returned, as the git reading returns it."""
        self.snap(START)
        tip = self.snap("delivery")
        self.assertEqual(self.foreign(ZERO, tip, {"outside": []}), tip)

    def test_a_tip_not_in_the_chain_returns_the_tip(self):
        """A tip the chain does not hold is returned as given, not read as clean."""
        start = self.snap(START)
        self.assertEqual(self.foreign(start, ZERO, {"outside": []}), ZERO)


if __name__ == "__main__":
    unittest.main()
