"""A read of a git pipe takes 1 MB at a time: one read of the whole cap commits that much memory on Windows, where a
list of file names cost 272 MB at a 256 MB cap (measured on a hosted runner, WIN-F)."""
import io
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_md_git  # noqa: E402


class Stream(io.BytesIO):
    """A stream that remembers the largest read asked of it."""

    def __init__(self, data):
        super().__init__(data)
        self.largest = 0

    def read(self, size=-1):
        """Read as BytesIO does, noting the size."""
        self.largest = max(self.largest, size)
        return super().read(size)


class Chunks(unittest.TestCase):
    """read_pipe gives what one big read gave, and never asks for more than 1 MB at once."""

    def test_the_bytes_under_at_and_over_the_cap_come_back_as_one_read_gave_them(self):
        for cap in (0, 1, 10, 3 * 2 ** 20):
            for size in (0, 1, cap - 1, cap, cap + 1, cap + 5, 2 * cap + 3):
                if size < 0:
                    continue
                data = bytes(index % 251 for index in range(size))
                stream = Stream(data)
                self.assertEqual(loop_md_git.read_pipe(stream, cap), data[:cap + 1], (cap, size))
                self.assertLessEqual(stream.largest, 1 << 20, (cap, size))

    def test_a_cap_of_256_mb_never_asks_for_more_than_1_mb(self):
        stream = Stream(b"a\0b\0")
        self.assertEqual(loop_md_git.read_pipe(stream, loop_md_git.MAX_GIT_BYTES), b"a\0b\0")
        self.assertLessEqual(stream.largest, 1 << 20)


if __name__ == "__main__":
    unittest.main()
