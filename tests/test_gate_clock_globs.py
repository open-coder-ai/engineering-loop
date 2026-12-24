"""GATE-CLOCK: a word with star folders is listed whole or counts as the folder in front of its first star."""
import glob
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_folders  # noqa: E402

FILES = ("a/x.md", "a/y.txt", "a/.hidden", "b/x.md", "b/sub/z.md", ".dot/x.md", "top.md", "a/[1].md")
WORDS = ("*", "*/", "*/*", "*/x.md", "*/*.md", "*/sub/*", "?/x.md", "[ab]/*", ".*/*", "*/.*", "a/*", "a/[[]1].md",
         "*/none", "none/*", "*/sub/", "**/x.md", "a//*.md", "*/../top.md", "top.md/*", "@(a|b)/x.md")


def made(case, names):
    """Return a new folder holding these empty files, removed with the test."""
    scratch = tempfile.TemporaryDirectory()
    case.addCleanup(scratch.cleanup)
    folder = os.path.realpath(scratch.name)
    for name in names:
        os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
        with open(os.path.join(folder, name), "w", encoding="utf-8"):
            pass
    return folder


class Listing(unittest.TestCase):
    """The walk finds what glob.glob found, and stops at the bound."""

    def test_the_walk_finds_what_glob_finds(self):
        folder = made(self, FILES)
        for word in WORDS:
            path = os.path.join(folder, word)
            self.assertEqual(gate_folders.listing(path), sorted(glob.glob(path)), word)

    def test_more_names_than_the_limit_count_as_the_folder_in_front_of_the_star(self):
        folder = made(self, [f"big/{number}.log" for number in range(6)])
        with mock.patch.object(gate_folders, "GLOB_LIMIT", 6):
            self.assertEqual(len(gate_folders.named("big/*.log", folder)), 7)
        with mock.patch.object(gate_folders, "GLOB_LIMIT", 5):
            self.assertEqual(gate_folders.named("big/*.log", folder),
                             [os.path.join(folder, "big/*.log"), os.path.join(folder, "big")])

    def test_the_folder_in_front_climbs_with_the_dots_after_the_star(self):
        for word, front in (("big/*.log", "big"), ("big/1*", "big"), ("*", ""), ("big/*/../x", "big"),
                            ("big/*/../../x", ""), ("big/sub/*/../../../x", "")):
            self.assertEqual(os.path.normpath(gate_folders.folder_in_front(word, "/w")),
                             os.path.normpath(os.path.join("/w", front)), word)
        self.assertEqual(os.path.normpath(gate_folders.folder_in_front("/*/*/x", "/w")), os.sep)

    def test_a_word_past_its_own_time_counts_as_the_folder_in_front(self):
        folder = made(self, ["a/x.md"])
        with mock.patch.object(gate_folders, "LIST_SECONDS", -1):
            self.assertEqual(gate_folders.named("*/x.md", folder), [os.path.join(folder, "*/x.md"), folder])

    def test_no_folder_stays_open_while_the_walk_goes_deeper(self):
        folder = made(self, ["a/b/c/d/x.md"])
        held, real = [0, 0], os.scandir

        class Counted:
            def __init__(self, path):
                self.listed = real(path)

            def __enter__(self):
                held[0] += 1
                held[1] = max(held)
                return self.listed.__enter__()

            def __exit__(self, *error):
                held[0] -= 1
                return self.listed.__exit__(*error)

        with mock.patch.object(os, "scandir", Counted):
            self.assertEqual(len(gate_folders.listing(os.path.join(folder, "*/*/*/*/*.md"))), 1)
        self.assertEqual(held, [0, 1])

    def test_a_spent_clock_stops_the_walk_where_nothing_matches(self):
        folder = made(self, [f"{number}/f" for number in range(50)])
        listed, real = [], os.scandir

        def counted(path):
            listed.append(path)
            return real(path)

        with mock.patch.dict(gate_base.CLOCK, deadline=time.monotonic() - 1), \
                mock.patch.object(os, "scandir", counted):
            self.assertEqual(gate_folders.named("*/*/none", folder), [os.path.join(folder, "*/*/none"), folder])
        self.assertLessEqual(len(listed), 1)


if __name__ == "__main__":
    unittest.main()
