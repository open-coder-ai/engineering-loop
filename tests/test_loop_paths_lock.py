"""The reservation lock stays with its holder and is released only by its holder (review C-L 12)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "engineering-loop",
                                "scripts"))
import loop_paths  # noqa: E402
import loop_paths_lock  # noqa: E402


class ReservationLock(unittest.TestCase):
    """loop_paths.locked and loop_paths.unlock on a folder of their own."""

    def setUp(self):
        """Make the project folder; keep a waiting taker to a few tries."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = holder.name
        patch = mock.patch.object(loop_paths_lock, "LOCK_TRIES", 4)
        patch.start()
        self.addCleanup(patch.stop)

    def age(self, path, seconds):
        """Set the lock file's time back by this many seconds."""
        then = time.time() - seconds
        os.utime(path, (then, then))

    def gone(self, lock):
        """Make the lock file name a process that has ended, as a crashed holder leaves it."""
        with open(lock, encoding="utf-8") as handle:
            token = handle.read().split(" ")[0]
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        with open(lock, "w", encoding="utf-8") as handle:
            handle.write(f"{token} {child.pid}")

    def test_a_stale_lock_whose_holder_is_stopped_but_alive_is_kept(self):
        with mock.patch.object(loop_paths_lock, "LOCK_BEAT", 3600):  # no refresh: as if stopped with Ctrl-Z
            first = loop_paths.locked(self.folder)
            self.age(first, 121)
            with self.assertRaises(loop_paths.Failed):
                loop_paths.locked(self.folder)
            self.assertTrue(loop_paths_lock.holds(first))
            loop_paths.unlock(first)

    def test_a_held_lock_older_than_the_stale_time_is_not_taken_over_while_its_holder_is_alive(self):
        with mock.patch.object(loop_paths_lock, "LOCK_BEAT", 0.05):
            first = loop_paths.locked(self.folder)
            try:
                self.age(first, 121)
                time.sleep(0.4)  # the holder's beat has touched it again
                with self.assertRaises(loop_paths.Failed):
                    loop_paths.locked(self.folder)
                self.assertTrue(os.path.exists(first))
            finally:
                loop_paths.unlock(first)
        self.assertFalse(os.path.exists(first))

    def test_a_lock_whose_holder_is_gone_is_taken_over_once_stale(self):
        with mock.patch.object(loop_paths_lock, "LOCK_BEAT", 3600):
            first = loop_paths.locked(self.folder)
            self.gone(first)
            self.age(first, 121)
            second = loop_paths.locked(self.folder)
            self.assertEqual(str(second), str(first))
            loop_paths.unlock(second)
            loop_paths.unlock(first)  # the old holder finishes late: it has nothing to remove
        self.assertFalse(os.path.exists(first))

    def test_the_first_holder_does_not_delete_the_lock_of_the_one_who_took_over(self):
        with mock.patch.object(loop_paths_lock, "LOCK_BEAT", 3600):
            first = loop_paths.locked(self.folder)
            self.gone(first)
            self.age(first, 121)
            second = loop_paths.locked(self.folder)
            loop_paths.unlock(first)
            self.assertTrue(os.path.exists(second))
            with self.assertRaises(loop_paths.Failed):  # a third session is kept out while the second holds it
                loop_paths.locked(self.folder)
            loop_paths.unlock(second)
        self.assertFalse(os.path.exists(second))

    def test_a_free_lock_is_taken_held_and_released(self):
        first = loop_paths.locked(self.folder)
        self.assertTrue(os.path.exists(first))
        loop_paths.unlock(first)
        self.assertFalse(os.path.exists(first))
        again = loop_paths.locked(self.folder)
        loop_paths.unlock(again)
        loop_paths.unlock(again)  # a second release does nothing


if __name__ == "__main__":
    unittest.main()
