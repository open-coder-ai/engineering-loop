"""VERIFY-FIX-2 C-V-d7: a folder tree too deep for the interpreter is answered with a message, and the removal never
leaves the tree: a folder swapped for a link, or a Windows junction, is not followed."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

LEVELS = sys.getrecursionlimit() + 500
TOO_DEEP = "nested too deep to remove; delete it by hand"


def deep_tree(base, levels=LEVELS):
    """Make base/a/a/... levels deep one folder at a time (no path is built, so no recursion and no length limit)."""
    here = os.open(base, os.O_RDONLY)
    for _ in range(levels):
        os.mkdir("a", dir_fd=here)
        child = os.open("a", os.O_RDONLY, dir_fd=here)
        os.close(here)
        here = child
    os.close(here)


def flatten(base):
    """Remove base/a/a/... from the top down with short paths: the clean-up of these cases' own deep trees."""
    top, spare = os.path.join(base, "a"), os.path.join(base, "spare")
    while os.path.isdir(top):
        if os.path.isdir(os.path.join(top, "a")):
            os.rename(os.path.join(top, "a"), spare)
        os.rmdir(top)
        if os.path.isdir(spare):
            os.rename(spare, top)


def outside_files(parent):
    """Make a folder outside the tree holding three files; return (folder, names)."""
    outside = os.path.join(parent, "outside")
    os.makedirs(outside)
    for name in ("one", "two", "three"):
        with open(os.path.join(outside, name), "w", encoding="utf-8") as handle:
            handle.write("kept\n")
    return outside, ["one", "three", "two"]


class Removal(unittest.TestCase):
    """loop_paths.rmtree and the things it must not do."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = os.path.realpath(temp.name)
        self.folder = os.path.join(self.parent, "private")
        os.mkdir(self.folder)
        self.outside, self.names = outside_files(self.parent)

    @unittest.skipIf(os.name == "nt", "a path that deep does not open on Windows")
    def test_a_tree_deeper_than_the_recursion_limit_is_named_and_nothing_outside_is_touched(self):
        deep_tree(self.folder)
        self.addCleanup(flatten, self.folder)
        with self.assertRaises(OSError) as caught:
            loop_paths.rmtree(self.folder)
        self.assertIn(TOO_DEEP, str(caught.exception))
        self.assertIn(self.folder, str(caught.exception))
        self.assertIsNone(loop_paths.rmtree(self.folder, ignore_errors=True))
        self.assertTrue(os.path.isdir(self.folder))
        self.assertEqual(sorted(os.listdir(self.outside)), self.names)

    @unittest.skipIf(os.name == "nt", "making a symbolic link needs a privilege there")
    def test_a_sub_folder_swapped_for_a_link_as_it_is_listed_leaves_the_outside_files(self):
        sub = os.path.join(self.folder, "sub")
        os.mkdir(sub)
        real, swapped = os.scandir, []

        def swap_then_list(path="."):
            """Swap sub for a link to the outside folder the first time it is listed by name."""
            if path == sub and not swapped:
                swapped.append(True)
                os.rename(sub, os.path.join(self.parent, "aside"))
                os.symlink(self.outside, sub)
            return real(path)

        with mock.patch("os.scandir", swap_then_list):
            loop_paths.rmtree(self.folder, ignore_errors=True)
        self.assertEqual(swapped, [True], "the swap never happened")
        self.assertEqual(sorted(os.listdir(self.outside)), self.names)
        self.assertFalse(os.path.exists(self.folder))

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_a_junction_inside_the_folder_is_removed_and_its_target_keeps_its_files(self):
        import _winapi
        _winapi.CreateJunction(self.outside, os.path.join(self.folder, "junction"))
        loop_paths.rmtree(self.folder)
        self.assertFalse(os.path.exists(self.folder))
        self.assertEqual(sorted(os.listdir(self.outside)), self.names)

    def test_a_shallow_tree_with_a_closed_folder_is_still_removed(self):
        os.makedirs(os.path.join(self.folder, "closed", "inner"))
        os.chmod(os.path.join(self.folder, "closed"), 0)
        loop_paths.rmtree(self.folder)
        self.assertFalse(os.path.exists(self.folder))


if __name__ == "__main__":
    unittest.main()
