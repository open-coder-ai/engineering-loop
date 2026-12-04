"""Tests for `check_backlog.py design` in layout 2: what a feature is handed from its split's design.md."""
import os
import unittest

from helpers import run_script, write
from test_backlog_design import TWO_COMPONENTS
from test_check_backlog import MOCK, PERSON, edit
from test_check_backlog_layout2 import LOCK, SKELETON, Layout2, run


class FeatureDesign(Layout2):
    """A split with a design, a mock, and two features that name a screen each."""

    def setUp(self):
        super().setUp()
        write(self.split, "design.md", TWO_COMPONENTS)
        write(self.split, "design/S1-keys.html", MOCK)
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Areas: security, model-gate\n",
                                                      "- Areas: ui, security, model-gate\n- Screens: S1\n"))
        write(self.split, "project-skeleton/feature.md", edit(SKELETON, "- Areas: none\n", "- Areas: none\n- Screens: S2\n"))

    def hand(self, feature):
        """Run `design` for a feature of the split and return (exit code, stdout, stderr)."""
        return run_script("check_backlog.py", "design", self.split, "--feature", feature, env=PERSON)

    def test_the_split_with_its_design_passes_the_check_and_each_feature_does(self):
        self.assertEqual(run("check", self.split)[0], 0)
        self.assertEqual(run("check", self.feature("lock-key"))[0], 0)

    def test_a_feature_gets_its_screen_the_visual_language_its_components_and_its_mock_path(self):
        code, out, err = self.hand("lock-key")
        self.assertEqual((code, err), (0, ""))
        for text in ("design: lock-key is handed S1 from design.md", "## S1: Keys", "### Controls",
                     "## Visual language", "| Phrase box | S1 |", "- S1: design/S1-keys.html"):
            self.assertIn(text, out)

    def test_nothing_of_the_other_screen_is_handed_over(self):
        out = self.hand("lock-key")[1]
        for text in ("## S2: Help", "Help text", "## Flows", "- S2:"):
            self.assertNotIn(text, out)
        self.assertIn("## S2: Help", self.hand("project-skeleton")[1])

    def test_a_feature_that_names_no_screen_is_handed_nothing(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Areas: security, model-gate\n",
                                                      "- Areas: security, model-gate\n- Screens: none\n"))
        code, out, _ = self.hand("lock-key")
        self.assertEqual(code, 0, out)
        self.assertIn("names no screens ('Screens: none'): nothing from design.md is handed over", out)

    def test_a_screen_design_lacks_or_a_feature_the_split_lacks_is_refused(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Areas: security, model-gate\n",
                                                      "- Areas: security, model-gate\n- Screens: S9\n"))
        code, out, _ = self.hand("lock-key")
        self.assertEqual((code, "names S9, which design.md has no section for" in out), (1, True), out)
        code, out, err = self.hand("no-such-feature")
        self.assertEqual((code, "has no feature no-such-feature" in err), (2, True), err)

    def test_a_split_with_no_design_hands_nothing(self):
        os.remove(os.path.join(self.split, "design.md"))
        code, _, err = self.hand("lock-key")
        self.assertEqual((code, "has no design.md" in err), (2, True), err)

    def test_the_item_form_and_the_feature_form_are_one_or_the_other(self):
        code, _, err = run_script("check_backlog.py", "design", self.split, "--feature", "lock-key", "--item", "W001",
                                  env=PERSON)
        self.assertEqual(code, 2, err)
        code, _, err = run_script("check_backlog.py", "design", self.split, env=PERSON)
        self.assertEqual(code, 2, err)

    def test_a_feature_name_that_leaves_the_split_or_a_folder_that_is_no_split_is_refused(self):
        write(self.root, "demo/outside/feature.md", LOCK)
        for name in ("../outside", "../../demo/release-1/lock-key", "Lock_Key", "/etc"):
            code, out, err = self.hand(name)
            self.assertEqual((code, out), (2, ""), (name, err))
            self.assertIn("is not a feature name", err)
        write(self.root, "demo/fake/design.md", TWO_COMPONENTS)
        write(self.root, "demo/fake/lock-key/feature.md", LOCK)
        code, _, err = run_script("check_backlog.py", "design", os.path.join(self.project, "fake"), "--feature",
                                  "lock-key", env=PERSON)
        self.assertEqual((code, "is not a split" in err), (2, True), err)
        write(self.split, "plain-dir/notes.md", "x\n")
        code, _, err = self.hand("plain-dir")
        self.assertEqual((code, "has no feature plain-dir" in err), (2, True), err)


if __name__ == "__main__":
    unittest.main()
