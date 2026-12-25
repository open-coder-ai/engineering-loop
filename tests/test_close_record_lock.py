"""SEC-1d-lock: close_witness.note_begun and close_review.accept share the accept record under the record lock."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import close_review
import close_witness
import loop_paths
import person_step
import person_step_lock

ACCEPTED = "close-review-accepted.json"
HEAD = "a" * 40
ROUNDS, SECONDS = 300, 60


class RecordLock(unittest.TestCase):
    """A loop home with an empty accept record, and two writers of it."""

    def setUp(self):
        """Make the loop home and point the loop at it."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.path = os.path.join(self.home, ACCEPTED)
        person_step.write_file(self.path, {}, ACCEPTED)
        patcher = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self):
        """Return the accept record as written."""
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def accept(self, spec):
        """Run a person's accept-finding for spec with the open-row check and the agent signal stubbed."""
        args = mock.Mock(spec_dir=spec, head=HEAD, row="r" * 16, reason="read")
        with mock.patch.object(close_review.check_backlog, "agent_signal", return_value=None), \
                mock.patch.object(close_review, "open_rows", return_value=([("r" * 16, "row")], None)):
            self.assertEqual(close_review.accept(args, []), 0)

    def test_two_writers_racing_lose_no_entry(self):
        """In every round the witness note and the accepted row are both in the record afterwards."""
        lost, last = 0, time.monotonic() + SECONDS
        for number in range(ROUNDS):
            if time.monotonic() > last:
                break
            noted, accepted = os.path.join(self.home, f"noted{number}"), os.path.join(self.home, f"accepted{number}")
            start = threading.Barrier(2)

            def note():
                start.wait()
                close_witness.note_begun(noted, HEAD)

            def take():
                start.wait()
                self.accept(accepted)

            threads = [threading.Thread(target=note), threading.Thread(target=take)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            record = self.record()
            lost += (HEAD not in record.get("begun", {}).get(noted, [])) + (accepted not in record)
            lost += sum(os.path.join(self.home, f"accepted{old}") not in record for old in range(number))
        print(f"lost entries in {number + 1} rounds, those of earlier rounds counted: {lost}")
        self.assertEqual(lost, 0)

    @unittest.skipUnless(os.name == "nt", "what a file refused for a moment does is a matter of Windows")
    def test_what_the_old_reading_loses_is_printed(self):
        """The reading as it was until 0.4.4, which asked os.path.exists first: its count is evidence, not a verdict."""
        def old():
            if not os.path.exists(self.path):
                print("os.path.exists said no while the record was there:", os.path.lexists(self.path))
                return {}
            with open(self.path, encoding="utf-8") as handle:
                return json.load(handle)
        with mock.patch.object(close_witness, "held", old), mock.patch.object(close_review, "held_record", old):
            try:
                self.test_two_writers_racing_lose_no_entry()
                print("old reading: nothing lost")
            except AssertionError as error:
                print("old reading:", error)

    def test_a_record_that_is_refused_is_never_taken_for_an_empty_one(self):
        """os.path.exists says no for a file Windows refuses for a moment: every record that is written back is opened,
        and only "no such file" is empty."""
        loop_paths.allow_local_remote(os.path.join(self.home, "one.git"))
        for name, text in (("repos.json", '{"projects": {"/p": {"specs": "/s", "root": "/p"}}}'),
                           ("folder-mode.json", '{"/p": {"state": "/s"}}')):
            with open(os.path.join(self.home, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        close_witness.note_begun(self.home, HEAD)
        real = os.path.exists
        with mock.patch.object(os.path, "exists", side_effect=lambda path: not str(path).startswith(self.home)
                               and real(path)):
            self.assertIn("begun", close_witness.held())
            self.assertIn("begun", close_review.held_record())
            self.assertIn("/p", loop_paths.read_links(self.home)["projects"])
            self.assertIn("/p", loop_paths.folder_records())
        with mock.patch.object(person_step_lock, "read_text", side_effect=PermissionError(13, "refused")), \
                mock.patch.object(person_step_lock, "HELD_WAIT", 0):
            for read in (close_witness.held, lambda: loop_paths.read_links(self.home), loop_paths.folder_records,
                         lambda: loop_paths.allow_local_remote(os.path.join(self.home, "two.git"))):
                with self.assertRaises((ValueError, loop_paths.NotSet, loop_paths.CannotCheck)):
                    read()
            with self.assertRaises(SystemExit):
                close_review.held_record()
        self.assertEqual(loop_paths.local_remote_record(), {os.path.realpath(os.path.join(self.home, "one.git"))})

    def test_a_lock_held_by_another_owner_stops_the_writers_and_is_not_taken_over(self):
        """Both writers stop after the wait; the other owner's lock file stays as it was and the record is unchanged."""
        lock = os.path.join(self.home, loop_paths.RECORD_LOCK)
        with open(lock, "w", encoding="utf-8") as handle:
            handle.write("someone else")
        before = self.record()
        with mock.patch.object(loop_paths, "RECORD_LOCK_TRIES", 3), mock.patch.object(loop_paths.time, "sleep"):
            with self.assertRaises(SystemExit):
                close_witness.note_begun(os.path.join(self.home, "spec"), HEAD)
            with self.assertRaises(SystemExit):
                self.accept(os.path.join(self.home, "spec"))
        with open(lock, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "someone else")
        self.assertEqual(self.record(), before)


if __name__ == "__main__":
    unittest.main()
