"""VERIFY-FIX-2 C-V-d7: the verify box's clean-up removes a folder tree deeper than the interpreter's limit."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402


def deep_tree(base, levels):
    """Make base/a/a/... levels deep one folder at a time (no path is built, so no recursion and no length limit)."""
    here = os.open(base, os.O_RDONLY)
    for _ in range(levels):
        os.mkdir("a", dir_fd=here)
        child = os.open("a", os.O_RDONLY, dir_fd=here)
        os.close(here)
        here = child
    os.close(here)


@unittest.skipIf(os.name == "nt", "a path that deep does not open on Windows")
class DeepTree(unittest.TestCase):
    """loop_paths.rmtree on a tree far deeper than sys.getrecursionlimit()."""

    def test_a_tree_deeper_than_the_recursion_limit_is_removed(self):
        with tempfile.TemporaryDirectory() as parent:
            folder = os.path.join(parent, "private")
            os.mkdir(folder)
            deep_tree(folder, sys.getrecursionlimit() + 500)
            loop_paths.rmtree(folder)
            self.assertFalse(os.path.exists(folder))

    def test_a_shallow_tree_with_a_closed_folder_is_still_removed(self):
        with tempfile.TemporaryDirectory() as parent:
            folder = os.path.join(parent, "private")
            os.makedirs(os.path.join(folder, "closed", "inner"))
            os.chmod(os.path.join(folder, "closed"), 0)
            loop_paths.rmtree(folder)
            self.assertFalse(os.path.exists(folder))


if __name__ == "__main__":
    unittest.main()
