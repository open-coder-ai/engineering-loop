"""Tests for select_checks.py in layout 2: the check packs of a split are read, none silently left out."""
import os
import sys
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write
from test_check_backlog_layout2 import DOCUMENTS, LOCK, build_project

sys.path.insert(0, SCRIPTS)

PACK = '<!-- area: {"paths": ["src/gate/*"], "signals": []} -->\n# Checks: model\n'
OTHER = '<!-- area: {"paths": ["src/other/*"], "signals": []} -->\n# Checks: other\n'


class Packs(RepoCase):
    """A production repo, a specs repo with a layout-2 project, and a change under src/gate."""

    def setUp(self):
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.name = os.path.basename(self.repo)
        write(self.repo, "src/gate/model.py", "x = 1\n")
        write(self.repo, "src/other/more.py", "x = 2\n")
        self.base = self.commit("existing")
        write(self.repo, "src/gate/model.py", "x = 3\n")
        write(self.repo, "src/other/more.py", "x = 4\n")
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}

    def split(self, name="release-1", pack=PACK):
        """Add a split with a check pack of its own (the first split has the features) and return its folder."""
        first = name == "release-1"
        return build_project(self.specs, name, None if first else {}, project=self.name, **{
            "preflight.md": DOCUMENTS["preflight.md"].replace("release-1", name),
            "checks/model-gate.md": pack if first else None, f"checks/{name}-pack.md": None if first else pack})

    def diff(self, *extra):
        """Run the diff selection on the production repo's working tree."""
        return run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, *extra, env=self.env)

    def test_a_pack_in_the_only_split_is_found_without_an_argument(self):
        self.split()
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): model-gate", out)
        self.assertIn("- model-gate: changed file src/gate/model.py", out)

    def test_the_packs_of_two_splits_are_never_chosen_for_the_person(self):
        self.split()
        self.split("bugs", OTHER)
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("splits bugs, release-1 each hold check packs; name one with --split or --feature", err)

    def test_the_split_or_the_feature_names_the_packs(self):
        self.split()
        self.split("bugs", OTHER)
        for flag, value in (("--split", "release-1"), ("--feature", "lock-key")):
            code, out, err = self.diff(flag, value)
            self.assertEqual(code, 0, out + err)
            self.assertIn("checks (diff): model-gate", out)
        code, out, err = self.diff("--split", "bugs")
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): bugs-pack", out)
        self.assertNotIn("model-gate", out)

    def test_a_feature_of_another_split_is_read_through_its_own_split(self):
        self.split()
        self.split("bugs", OTHER)
        write(self.specs, f"{self.name}/bugs/fix-it/feature.md", LOCK.replace("lock-key", "fix-it"))
        code, out, err = self.diff("--feature", "fix-it")
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): bugs-pack", out)
        self.assertNotIn("model-gate", out)

    def test_a_split_or_feature_that_is_not_there_is_refused(self):
        self.split()
        code, out, err = self.diff("--split", "nowhere")
        self.assertEqual((code, "there is no split nowhere" in err), (2, True), out + err)
        code, out, err = self.diff("--feature", "no-such-feature")
        self.assertEqual((code, "there is no feature no-such-feature" in err), (2, True), out + err)

    def test_a_split_with_no_checks_folder_leaves_the_built_in_areas_alone(self):
        build_project(self.specs, project=self.name, **{"checks/model-gate.md": None})
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): none", out)

    def test_a_given_folder_still_wins(self):
        self.split()
        folder = os.path.join(self.specs, "elsewhere")
        write(folder, "own.md", OTHER)
        code, out, err = self.diff("--project-checks", folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): own", out)
        self.assertNotIn("model-gate", out)

    def test_a_feature_and_a_split_that_does_not_hold_it_are_refused(self):
        self.split()
        self.split("bugs", OTHER)
        code, out, err = self.diff("--feature", "lock-key", "--split", "bugs")
        self.assertEqual(code, 2, out + err)
        self.assertIn("the feature lock-key is in split release-1, not bugs", err)

    def test_a_feature_whose_split_has_no_packs_never_borrows_another_splits(self):
        self.split("bugs", OTHER)
        build_project(self.specs, project=self.name, **{"checks/model-gate.md": None})
        code, out, err = self.diff("--feature", "lock-key")
        self.assertEqual(code, 0, out + err)
        self.assertIn("checks (diff): none", out)


if __name__ == "__main__":
    unittest.main()
