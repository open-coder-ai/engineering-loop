"""loop_paths.exclusive: a held lock is never taken over, and a release never removes someone else's lock."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402


class RecordLock(unittest.TestCase):
    """A temporary loop home and a short wait."""

    def setUp(self):
        """A home folder, and a wait of three tries."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.home = holder.name
        self.lock = os.path.join(self.home, loop_paths.RECORD_LOCK)
        self.record = os.path.join(self.home, "rec.json")
        patch = mock.patch.object(loop_paths, "RECORD_LOCK_TRIES", 3)
        patch.start()
        self.addCleanup(patch.stop)

    def add(self, name):
        """Read, change and publish the record under the lock."""
        with loop_paths.exclusive(self.home, "the test record"):
            found = {}
            if os.path.exists(self.record):
                with open(self.record, encoding="utf-8") as handle:
                    found = json.load(handle)
            found[name] = 1
            loop_paths.replace_record(self.record, json.dumps(found))

    def test_an_aged_foreign_lock_is_not_taken_over_and_no_write_is_lost(self):
        with loop_paths.exclusive(self.home, "the test record"):
            old = time.time() - 600
            os.utime(self.lock, (old, old))
            with self.assertRaises(SystemExit):
                self.add("B")
            with open(self.lock, encoding="utf-8") as handle:
                self.assertTrue(handle.read())
            loop_paths.replace_record(self.record, json.dumps({"A": 1}))
        self.assertFalse(os.path.exists(self.lock))
        with open(self.record, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"A": 1})

    def test_the_wait_message_names_the_lock_file_the_record_and_the_remedy(self):
        with open(self.lock, "w", encoding="utf-8") as handle:
            handle.write("someone")
        with mock.patch("builtins.print") as shown, self.assertRaises(SystemExit):
            self.add("B")
        said = shown.call_args[0][0]
        for part in (self.lock, "the test record", "only if no engineering-loop run is active"):
            self.assertIn(part, said)

    def test_release_never_removes_a_lock_someone_else_owns(self):
        with loop_paths.exclusive(self.home, "the test record"):
            with open(self.lock, "w", encoding="utf-8") as handle:
                handle.write("another owner")
        with open(self.lock, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "another owner")

    def test_replace_record_retries_a_refused_replace_then_stops(self):
        calls = []

        def refused(*_):
            """Refuse every replace the way Windows does for a file held open."""
            calls.append(1)
            raise PermissionError(13, "in use")
        with mock.patch.object(loop_paths, "write_atomic", refused), mock.patch.object(time, "sleep"), \
                mock.patch("builtins.print"), self.assertRaises(SystemExit):
            loop_paths.replace_record(self.record, "{}")
        self.assertEqual(len(calls), 20)


if __name__ == "__main__":
    unittest.main()
