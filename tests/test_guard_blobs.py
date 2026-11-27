"""Tests for the batch blob reader: one process pair for many blobs, size before bytes, bad names unreadable."""
import os
import sys
import unittest

from guard_fixtures import GitCase
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
from guard_checks import gitchange  # noqa: E402
from guard_checks.blobs import Blobs  # noqa: E402


class Reader(GitCase):
    """Blobs asked of the reader come back byte for byte, or as the reason they did not."""

    def setUp(self):
        """Commit a text file, a binary file and a folder, and open a reader on the repository."""
        super().setUp()
        self.commit({"a.txt": "hello\n", "bin.dat": bytes(range(256)) * 4, "d/e.txt": "x\n", "empty.txt": ""})
        env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.blobs = Blobs(gitchange.HARDENED, self.repo, env)
        self.addCleanup(self.blobs.close)

    def sha(self, name):
        """Return the object name of a path at HEAD."""
        return self.git("rev-parse", f"HEAD:{name}")

    def test_blobs_come_back_exactly_including_binary_and_empty_ones_and_many_in_a_row(self):
        for _ in range(3):
            self.assertEqual(self.blobs.get(self.sha("a.txt"), 100), (b"hello\n", None))
            self.assertEqual(self.blobs.get(self.sha("bin.dat"), 5000), (bytes(range(256)) * 4, None))
            self.assertEqual(self.blobs.get(self.sha("empty.txt"), 100), (b"", None))

    def test_a_blob_over_the_limit_is_too_large_and_is_never_asked_of_the_read_process(self):
        self.assertEqual(self.blobs.get(self.sha("bin.dat"), 10), (None, "too-large"))
        self.assertNotIn(self.sha("bin.dat"), self.blobs.read)
        self.assertEqual(self.blobs.get(self.sha("a.txt"), 100)[1], None, "the reader is still in step")

    def test_a_missing_object_a_tree_and_a_name_that_is_no_object_name_are_unreadable(self):
        for name in ("0" * 40, self.sha("d"), "HEAD", "a" * 40 + "\nHEAD", "", "--help"):
            self.assertEqual(self.blobs.get(name, 100), (None, "unreadable"), repr(name))
        self.assertEqual(self.blobs.get(self.sha("d/e.txt"), 100), (b"x\n", None), "and the reader is still in step")


if __name__ == "__main__":
    unittest.main()
