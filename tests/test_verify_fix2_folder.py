"""VERIFY-FIX-2 C-V-d8: the folder checkout registry is changed under the loop's record lock, as git mode's is."""
import argparse
import os
import sys
import subprocess
import threading
import time
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_verify_fix2_tree import deep_tree, flatten
from test_verify_folder import FolderCase

sys.path.insert(0, SCRIPTS)
import folder_backend  # noqa: E402
import loop_paths  # noqa: E402
import verify_folder  # noqa: E402


class RegistryLock(FolderCase):
    """prepare and clean wait for a held record lock instead of writing past it."""

    def paths(self, *args):
        """Save folder mode in this process (the `set` step is a person's, not the case under test)."""
        options = dict(zip(args[1::2], args[2::2]))
        wanted = argparse.Namespace(folder=options["--folder"], state=options["--state"],
                                    specs_folder=options["--specs-folder"])
        old = os.environ.get("ENGINEERING_LOOP_HOME")
        os.environ["ENGINEERING_LOOP_HOME"] = self.home
        try:
            return loop_paths.save_folder(wanted), "", ""
        finally:
            if old is None:
                os.environ.pop("ENGINEERING_LOOP_HOME")
            else:
                os.environ["ENGINEERING_LOOP_HOME"] = old

    def snapshot(self):
        """Take the snapshot in this process (the `snapshot` step is a person's, not the case under test)."""
        folder_backend.do_snapshot(folder_backend.parser().parse_args(["--state", self.state, "snapshot",
                                                                       self.folder]))

    def waits_then_finishes(self, step):
        """Run step in a thread while the record lock is held: it must still be waiting after a second, and finish
        with exit 0 once the lock is let go. Return its (code, out, err)."""
        done = []
        thread = threading.Thread(target=lambda: done.append(step()))
        with loop_paths.exclusive(self.home, "a test holding the checkout registry"):
            thread.start()
            time.sleep(1.5)
            still_waiting = thread.is_alive()
        thread.join(60)
        self.assertTrue(still_waiting, "the step wrote the registry while another process held its lock")
        self.assertEqual(done[0][0], 0, done[0])
        return done[0]

    def test_prepare_waits_for_a_held_lock_and_then_records_the_copy(self):
        code, out, err = self.waits_then_finishes(self.prepare)
        self.assertIn("checkout: ", out)

    def test_clean_waits_for_a_held_lock_and_then_removes_the_record(self):
        checkout = self.prepared()
        self.waits_then_finishes(lambda: self.verify("clean", checkout))
        self.assertFalse(os.path.exists(checkout))

class Reports(FolderCase):
    """status says what it found: an unreadable file is not a removed one, and a .git added to a copy is named."""
    paths = RegistryLock.paths
    snapshot = RegistryLock.snapshot

    def test_a_file_that_cannot_be_read_is_not_reported_as_removed(self):
        checkout = self.prepared()
        real = folder_backend.scan

        def lost(root, state, limits, blobs=None):
            """Scan as usual, but report src/b.txt as a file that could not be opened."""
            files, skipped, unreadable = real(root, state, limits, blobs)
            return {name: info for name, info in files.items() if name != "src/b.txt"}, skipped, ["src/b.txt"]

        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            with mock.patch.object(folder_backend, "scan", lost):
                with self.assertRaises(verify_folder.Cannot) as caught:
                    verify_folder.differences(checkout)
        self.assertIn("could not be read: src/b.txt", str(caught.exception))
        self.assertNotIn("removed", str(caught.exception))

    def test_a_file_that_is_really_gone_is_still_reported_as_removed(self):
        checkout = self.prepared()
        os.remove(os.path.join(checkout, "src", "b.txt"))
        code, out, _ = self.verify("status", checkout)
        self.assertEqual(code, 1, out)
        self.assertIn("removed: src/b.txt", out)

    @unittest.skipIf(os.name == "nt", "a path that deep does not open on Windows")
    def test_clean_of_a_copy_nested_too_deep_says_so_and_keeps_its_record(self):
        checkout = self.prepared()
        deep_tree(checkout)
        self.addCleanup(flatten, checkout)
        code, _, err = self.verify("clean", checkout)
        self.assertEqual(code, 2, err)
        self.assertIn("nested too deep to remove; delete it by hand", err)
        self.assertNotIn("Traceback", err)
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            self.assertIn(os.path.realpath(checkout), verify_folder.read_registry())

    def test_a_git_folder_added_to_a_copy_is_named_not_called_a_missing_marker(self):
        checkout = self.prepared()
        subprocess.run(["git", "init", "-q", checkout], check=True)
        for command in ("status", "clean"):
            code, _, err = self.verify(command, checkout)
            self.assertEqual(code, 2, err)
            self.assertIn("folder-mode copy that now holds a .git folder", err)
            self.assertNotIn("no marker", err)
        self.assertTrue(os.path.isdir(checkout), "the copy is left alone")


if __name__ == "__main__":
    unittest.main()
