"""Tests for the snapshot's file read: every byte each time, no more asked for than the file needs, the cap held."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import loop_paths_below as below  # noqa: E402
import loop_paths_records  # noqa: E402
import person_step_lock  # noqa: E402

FLAGS = os.O_RDONLY | getattr(os, "O_BINARY", 0)


class ReadBelow(unittest.TestCase):
    """read_below returns what the file holds now, whatever its size."""

    def setUp(self):
        """Hold a folder open as the snapshot does."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.realpath(folder.name)
        self.held = below.open_dir(self.folder)
        self.addCleanup(below.close, self.held)

    def put(self, data):
        """Write the file the tests read."""
        with open(os.path.join(self.folder, "f"), "wb") as handle:
            handle.write(data)

    def read(self):
        """Read it as the snapshot does."""
        return loop_paths.read_below(self.held, "f", "f")

    def test_every_size_comes_back_whole(self):
        for size in (0, 1, 4095, 4096, 4097, (1 << 20) + 5, (3 << 20) + 1):
            data = os.urandom(size)
            self.put(data)
            self.assertEqual(self.read(), data, size)

    def test_a_small_file_is_not_asked_for_with_the_whole_cap(self):
        self.put(b"x" * 100)
        real, asked = os.read, []
        with mock.patch.object(below.os, "read", side_effect=lambda d, n: asked.append(n) or real(d, n)):
            self.assertEqual(self.read(), b"x" * 100)
        self.assertLessEqual(max(asked), 4096)

    def test_a_changed_file_of_the_same_size_and_time_is_read_anew(self):
        self.put(b"first")
        path = os.path.join(self.folder, "f")
        before = os.stat(path)
        self.assertEqual(self.read(), b"first")
        self.put(b"other")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(self.read(), b"other")

    def test_a_file_that_grows_after_its_size_was_taken_is_read_to_its_end(self):
        self.put(b"x" * 10000)
        real = os.fstat

        def smaller(descriptor):
            """Say the file is shorter than it is, as when it grew since."""
            found = list(real(descriptor))
            found[6] = 3
            return os.stat_result(found)
        descriptor = os.open(os.path.join(self.folder, "f"), FLAGS)
        self.addCleanup(os.close, descriptor)
        with mock.patch.object(below.os, "fstat", smaller):
            self.assertEqual(below.read_up_to(descriptor, 1 << 20), b"x" * 10000)

    def test_a_file_over_the_cap_is_refused_and_one_at_the_cap_is_read(self):
        with mock.patch.object(loop_paths, "COPY_LIMIT", 5000):
            self.put(b"x" * 5000)
            self.assertEqual(len(self.read()), 5000)
            self.put(b"x" * 5001)
            with self.assertRaisesRegex(loop_paths.NotSet, "larger than 5000 bytes"):
                self.read()


class Claim(unittest.TestCase):
    """The claim file is read while another reserve replaces it, which Windows refuses for a moment."""

    def setUp(self):
        """Write a claim; act as Windows, without sleeping."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        with open(os.path.join(self.folder, loop_paths_records.CLAIM), "w", encoding="utf-8") as handle:
            handle.write("host/owner/name\n")
        for patch in (mock.patch.object(person_step_lock, "WINDOWS", True),
                      mock.patch.object(person_step_lock.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_claim_refused_twice_is_read_on_the_third_try(self):
        real, refused = open, [PermissionError(13, "Permission denied")] * 2

        def held(*args, **kwargs):
            """Refuse while refusals are left, then open."""
            if refused:
                raise refused.pop()
            return real(*args, **kwargs)
        with mock.patch("builtins.open", held):
            self.assertEqual(loop_paths_records.folder_claim(self.folder), "host/owner/name")

    def test_a_lasting_refusal_ends_in_the_same_error(self):
        with mock.patch("builtins.open", side_effect=PermissionError(13, "Permission denied")) as opened, \
                self.assertRaises(loop_paths.NotSet) as raised:
            loop_paths_records.folder_claim(self.folder)
        path = os.path.join(self.folder, loop_paths_records.CLAIM)
        self.assertEqual(str(raised.exception), f"cannot read {path}: Permission denied")
        self.assertEqual(opened.call_count, person_step_lock.HELD_TRIES)


if __name__ == "__main__":
    unittest.main()
