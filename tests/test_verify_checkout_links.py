"""WIN-H: a link git wrote as a plain file (Windows) is judged by its target, so a commit that leaves the checkout is
refused there too, and a link that stays inside is not."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import verify_checkout  # noqa: E402
import verify_checkout_links as links  # noqa: E402


class Leaves(unittest.TestCase):
    """leaves(): the same answers a real link would get."""

    def test_a_target_that_goes_up_past_the_top_or_is_absolute_leaves(self):
        for target in ("../outside.txt", "a/../../x", "/etc/passwd", "C:\\Users\\x\\secret", "..\\x"):
            self.assertTrue(links.leaves("link", {"link": target}), target)

    def test_a_name_on_the_way_that_is_a_link_is_followed(self):
        self.assertTrue(links.leaves("chain", {"chain": "dot/..", "dot": "."}))
        self.assertTrue(links.leaves("d/chain", {"d/chain": "up/..", "d/up": ".."}))

    def test_a_target_that_stays_inside_does_not_leave(self):
        self.assertFalse(links.leaves("docs/a", {"docs/a": "../b"}))
        self.assertFalse(links.leaves("a", {"a": "sub/./x", "sub": "other"}))
        self.assertFalse(links.leaves("d/chain", {"d/chain": "up/x", "d/up": "."}))

    def test_a_loop_of_links_leaves(self):
        self.assertTrue(links.leaves("a", {"a": "b", "b": "a"}))
        self.assertTrue(links.leaves("a", {"a": "a"}))


class PlainFiles(unittest.TestCase):
    """refuse_escaping_links on a checkout where git wrote every link as a plain file."""

    def checkout(self, entries):
        """Return a folder holding each name as a plain file with its target, and the names."""
        top = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, top, True)
        for name, text in entries.items():
            write(top, name, text)
        return top, list(entries)

    def test_a_plain_file_link_that_leaves_is_refused_and_one_inside_passes(self):
        top, names = self.checkout({"up": "../outside.txt", "dot": "."})
        with self.assertRaises(SystemExit):
            verify_checkout.refuse_escaping_links(top, names)
        top, names = self.checkout({"in": "dot/x", "dot": ".", "docs/b": "../in"})
        verify_checkout.refuse_escaping_links(top, names)
        self.assertTrue(os.path.isfile(os.path.join(top, "in")))


if __name__ == "__main__":
    unittest.main()
