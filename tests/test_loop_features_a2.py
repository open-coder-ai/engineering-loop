"""`split add` with no name in a clone behind its upstream (review C-L 16)."""
import unittest

from test_loop_features import Features


class BehindUpstream(Features):
    """The first clone of the specs repo adds release-1 and pushes; self.specs has not pulled it."""

    def other_adds_release_1(self):
        """Add a split in the second clone and push it."""
        self.ok("split", "add", "--name", "release-1", specs=self.clone)

    def test_a_split_add_with_no_name_in_a_clone_behind_picks_the_next_number(self):
        self.other_adds_release_1()
        self.assertIn("split: release-2", self.ok("split", "add"))

    def test_the_split_it_picked_is_pushed_beside_the_other_clones(self):
        self.other_adds_release_1()
        self.ok("split", "add")
        files = self.remote_files()
        self.assertTrue(any("release-1/split.md" in name for name in files))
        self.assertTrue(any("release-2/split.md" in name for name in files))

    def test_a_named_split_that_exists_upstream_says_to_pull_first(self):
        self.other_adds_release_1()
        code, _, err = self.features("split", "add", "--name", "release-1")
        self.assertEqual(code, 2, err)
        self.assertIn("taken", err)
        self.assertIn("pull first", err)

    def test_the_first_split_of_a_project_is_still_release_1(self):
        self.assertIn("split: release-1", self.ok("split", "add"))

    def test_a_clone_that_is_current_still_numbers_from_its_own_splits(self):
        self.ok("split", "add", "--name", "release-4")
        self.assertIn("split: release-5", self.ok("split", "add"))


if __name__ == "__main__":
    unittest.main()
