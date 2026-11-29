"""A lock file being deleted on Windows raises PermissionError; the locks wait for it as for one that exists."""
import errno
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import collect_run_summary  # noqa: E402
import loop_paths  # noqa: E402

REAL_OPEN = os.open


def busy_then_free(times, error=PermissionError):
    """Return an os.open stand-in that refuses an exclusive create `times` times, then creates the file."""
    calls = []

    def fake(path, flags, *rest):
        if flags & os.O_EXCL and len(calls) < times:
            calls.append(path)
            raise error(errno.EACCES, "Permission denied", path)
        return REAL_OPEN(path, flags, *rest)
    return fake, calls


class WindowsLockContention(unittest.TestCase):
    """On Windows EACCES means "held", so each lock retries; elsewhere it is a real refusal and is raised."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(loop_paths.rmtree, self.folder)
        sleep = mock.patch("time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def windows(self, times):
        fake, calls = busy_then_free(times)
        for patch in (mock.patch.object(os, "name", "nt"), mock.patch.object(os, "open", fake)):
            patch.start()
            self.addCleanup(patch.stop)
        return calls

    def test_the_reservation_lock_waits_through_eacces_on_windows(self):
        calls = self.windows(3)
        path = loop_paths.locked(self.folder)
        self.assertEqual((len(calls), os.path.exists(path)), (3, True))

    def test_the_record_lock_waits_through_eacces_on_windows(self):
        calls = self.windows(3)
        with loop_paths.exclusive(self.folder, "the record"):
            self.assertTrue(os.path.exists(os.path.join(self.folder, loop_paths.RECORD_LOCK)))
        self.assertEqual(len(calls), 3)
        self.assertFalse(os.path.exists(os.path.join(self.folder, loop_paths.RECORD_LOCK)))

    def test_the_budget_lock_waits_through_eacces_on_windows(self):
        calls = self.windows(3)
        with mock.patch.object(collect_run_summary, "log_path", lambda spec: os.path.join(spec, ".run", "x.jsonl")):
            with collect_run_summary.budget_lock(self.folder):
                self.assertTrue(os.path.exists(os.path.join(self.folder, ".run", "budget.lock")))
        self.assertEqual(len(calls), 3)

    def test_a_lock_held_through_every_try_still_stops_on_windows(self):
        self.windows(10 ** 6)
        with self.assertRaises(SystemExit):
            with loop_paths.exclusive(self.folder, "the record"):
                pass
        with self.assertRaises(loop_paths.Failed):
            loop_paths.locked(self.folder)

    def test_eacces_on_every_try_with_no_lock_file_says_permission_not_held(self):
        self.windows(10 ** 6)
        with self.assertRaises(loop_paths.Failed) as caught:
            loop_paths.locked(self.folder)
        self.assertIn("permission denied", str(caught.exception))
        self.assertNotIn("another reservation holds", str(caught.exception))
        self.assertIn(os.path.join(self.folder, loop_paths.LOCK), str(caught.exception))
        for hold in (lambda: loop_paths.exclusive(self.folder, "the record"), lambda: self.budget()):
            with mock.patch("sys.stderr", new_callable=io.StringIO) as err, self.assertRaises(SystemExit):
                with hold():
                    pass
            self.assertIn("permission denied", err.getvalue())
            self.assertNotIn("locked by", err.getvalue())
            self.assertNotIn("another begin holds", err.getvalue())

    def test_a_lock_file_held_through_every_try_still_says_held(self):
        fake, _ = busy_then_free(10 ** 6, error=FileExistsError)
        with mock.patch.object(os, "open", fake), self.assertRaises(loop_paths.Failed) as caught:
            loop_paths.locked(self.folder)
        self.assertIn("another reservation holds", str(caught.exception))

    def budget(self):
        """Return the budget lock of self.folder taken as a spec folder (its lock goes in .run/)."""
        return collect_run_summary.budget_lock(self.folder)

    def test_eacces_is_raised_not_retried_off_windows(self):
        fake, calls = busy_then_free(1)
        with mock.patch.object(os, "name", "posix"), mock.patch.object(os, "open", fake):
            with self.assertRaises(PermissionError):
                loop_paths.locked(self.folder)
        self.assertEqual(len(calls), 1)

    def test_other_errors_are_raised_on_windows(self):
        fake, _ = busy_then_free(1, error=FileNotFoundError)
        with mock.patch.object(os, "name", "nt"), mock.patch.object(os, "open", fake):
            with self.assertRaises(FileNotFoundError):
                loop_paths.locked(self.folder)


if __name__ == "__main__":
    unittest.main()
