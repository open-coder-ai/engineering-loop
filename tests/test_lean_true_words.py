"""Three small sentences that must be true: what was asked, what was forbidden, and that nothing was changed."""
import os
import sys
import unittest

from helpers import SCRIPTS, write
from lean_end_case import LeanCase
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import lean_asked  # noqa: E402
import lean_facts_tree as trees  # noqa: E402
import lean_kinds  # noqa: E402
import lean_limits  # noqa: E402
import lean_ship  # noqa: E402


class AskedForATest(unittest.TestCase):
    """The words test and cover ask for a test only when they do not speak of the program."""

    def test_a_wish_about_the_program(self):
        for text in ("Test the connection before the upload starts.", "Cover images must not be cut off on phones.",
                     "Test the config file at the start and exit 2 when it is wrong.", "Cover letters are optional.",
                     "Cover the table with a grey layer while it loads.", "Test every link once a day.",
                     "Test the token and refuse an old one."):
            with self.subTest(text):
                self.assertFalse(lean_asked.only_a_test([text]))
                self.assertFalse(lean_kinds.ASKS_TEST.search(text))

    def test_a_wish_for_a_test(self):
        for text in ("Add a test for slugify.", "Test slugify.", "Test that slugify joins words.", "Test the slugify function.",
                     "Test src/slug.py.", "Cover parse_date with tests.", "Cover the edge cases of slugify.",
                     "Please test formatPrice.", "Cover slug.slugify for empty text.", "Test `slugify` with an empty text."):
            with self.subTest(text):
                self.assertTrue(lean_asked.only_a_test([text]))


class Forbidden(unittest.TestCase):
    """A limit of the run is one the person puts on the run, not on the program they ask for."""

    def test_words_on_what_the_program_must_not_do(self):
        for text in ("Add a --dry-run flag to release.py: print the tag, do not push.", "With --dry-run, don't commit anything.",
                     "If the tag exists already, do not push it.", "When the range is empty, open no pull request.",
                     "If items are left in the queue, do not push them.", "In dry-run mode, do not push.", "With `--dry-run`, do not commit."):
            with self.subTest(text):
                limits, unsure, _ = lean_limits.standing(text, text, [])
                self.assertEqual(limits, [])
                self.assertTrue(unsure)  # said back once, and named at the end
                self.assertEqual(lean_limits.standing(text, text, ["no push"])[0], ["no push", "no pull request"])

    def test_a_limit_beside_words_on_the_program_stands(self):
        for text, limit in (("Add a --json flag to the export, but do not push.", "no push"),
                            ("Add a dry-run mode. Do not push.", "no push"), ("For now, don't commit.", "no commit"),
                            ("When you are done, do not open a pull request.", "no pull request"),
                            ("If the tests fail, do not push.", "no push"), ("If possible, don't push yet.", "no push"),
                            ("If it works, do not push.", "no push"), ("While I review, don't commit.", "no commit"),
                            ("Repair the export command: do not push.", "no push"), ("Do not push: I want to look first.", "no push"),
                            ("When everything works, don't push.", "no push"),
                            ("Fix the parser, do not commit anything.", "no commit"),
                            ("Do not push, and with --dry-run, do not push either.", "no push")):
            with self.subTest(text):
                self.assertEqual(lean_limits.standing(text, text, [])[0], lean_limits.expand([limit]))


class NothingChanged(LeanCase):
    """A new file in build/ that somebody named is the change; one nobody named is said."""

    def setUp(self):
        super().setUp()
        trees.note_untracked(self.run, self.repo)
        write(self.repo, "build/release.sh", "echo release\n")

    def shown(self, text):
        write(self.run, "shown.md", text)

    def test_a_file_in_a_build_folder_that_is_named_is_the_change(self):
        for text in ("P1: no test: a shell script\nAlso: build/release.sh\n", "P1: no test: a shell script\n"):
            with self.subTest(text):
                self.shown(text)
                if "Also" not in text:
                    self.points()
                    write(self.run, "points.md", "Request:\nx\nP1: x\nFiles: build/release.sh\nTouches: none\nAssumed: none\n")
                self.assertEqual(trees.taken(self.repo, self.run)[0], {"build/release.sh"})
                self.assertIn("build/release.sh", self.git("ls-tree", "-r", "--name-only", trees.tree_id(self.repo, self.run)))

    def test_one_that_is_not_named_stays_out_and_is_said(self):
        self.shown("P1: no test: nothing\n")
        self.assertEqual(trees.taken(self.repo, self.run)[0], set())
        self.record["facts"] = data.facts(files={"changed": [], "unsaid": []})
        said, after = lean_ship.ship(self.ctx)
        self.assertEqual(after, "")
        self.assertIn("Nothing was changed but build output, which is not taken into a change: build/release.sh.", said)

    def test_nothing_at_all_is_still_nothing(self):
        os.remove(os.path.join(self.repo, "build", "release.sh"))
        self.record["facts"] = data.facts(files={"changed": [], "unsaid": []})
        self.assertIn("Nothing was changed, so there is no pull request.", lean_ship.ship(self.ctx)[0])

    def test_what_stood_in_the_build_folder_before_is_the_persons(self):
        os.remove(os.path.join(self.run, trees.AT_OPEN))
        trees.note_untracked(self.run, self.repo)
        self.shown("P1: no test: nothing\nAlso: build/release.sh\n")
        self.assertEqual(trees.taken(self.repo, self.run)[0], set())


if __name__ == "__main__":
    unittest.main()
