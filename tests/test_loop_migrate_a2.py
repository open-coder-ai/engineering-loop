"""loop_migrate's dry run refuses what --apply cannot finish, and a BOM loses no backlog item (review C-L 14, 15)."""
import os
import unittest

from helpers import write
from test_check_backlog import BACKLOG, BRIEF, PREFLIGHT
from test_loop_migrate import NAME, TWO, Migration


class DryRunMatchesApply(Migration):
    """Item 14: every precondition apply meets is checked in the dry run, before anything changes."""

    def named_single(self):
        """Return the layout-1 files that name the project branch project/single."""
        return {"preflight_md": PREFLIGHT.replace("project/demo", "project/single"),
                "brief_md": BRIEF.replace("project/demo", "project/single")}

    def test_a_split_named_single_beside_single_runs_is_refused_by_the_dry_run(self):
        self.layout1(**self.named_single())
        self.spec_folder("003-hotfix")
        self.save("single run")
        before = self.tree()
        code, out, err = self.migrate(*TWO)
        self.assertEqual(code, 2, out + err)
        self.assertIn("single", err)
        self.assertEqual(self.tree(), before)

    def test_a_split_named_single_beside_single_runs_changes_nothing_with_apply(self):
        self.layout1(**self.named_single())
        self.spec_folder("003-hotfix")
        self.save("single run")
        self.refused("single", *TWO)

    def test_a_feature_named_like_a_folder_in_project_is_refused_by_the_dry_run(self):
        self.layout1()
        before = self.tree()
        code, out, err = self.migrate("--name", "W001=checks", "--name", "W002=lock-key")
        self.assertEqual((code, err), (0, ""), out)
        self.assertRegex(out, r"- W001 \(Skeleton\): .*checks")
        self.assertEqual(self.tree(), before)

    def test_a_feature_named_like_a_folder_in_project_changes_nothing_with_apply(self):
        self.layout1()
        self.refused("checks", "--name", "W001=checks", "--name", "W002=lock-key")

    def test_a_plan_apply_can_finish_still_passes_the_dry_run_and_applies(self):
        self.layout1()
        self.assertEqual(self.migrate(*TWO)[0], 0)
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        self.assertTrue(os.path.isfile(self.where("demo", "lock-key", "feature.md")))

    def test_a_single_run_beside_a_split_with_another_name_still_migrates(self):
        self.layout1()
        self.spec_folder("003-hotfix")
        self.save("single run")
        self.assertEqual(self.migrate("--apply", *TWO)[0], 0)
        self.assertTrue(os.path.isfile(self.where("single", "003-hotfix", "spec.md")))


class Bom(Migration):
    """Item 15: a backlog.md that starts with a byte order mark keeps its first item."""

    def untitled(self):
        """Return a backlog whose first line is the first item's heading, after a byte order mark."""
        return "\ufeff" + BACKLOG[BACKLOG.index("### W001"):]

    def test_the_first_item_of_a_backlog_with_a_bom_is_in_the_plan(self):
        self.layout1(backlog_md=self.untitled())
        code, out, err = self.migrate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("- W001 (Skeleton): not chosen", out)
        self.assertIn("- W002", out)

    def test_apply_keeps_the_first_item_as_a_feature(self):
        self.layout1(backlog_md=self.untitled())
        code, out, err = self.migrate("--apply", *TWO)
        self.assertEqual((code, err), (0, ""), out)
        text = self.read("demo", "project-skeleton", "feature.md")
        self.assertIn("migrated from W001: Skeleton", text)
        self.assertIn("lock-key", os.listdir(self.where("demo")))

    def test_a_backlog_with_no_mark_is_planned_as_before(self):
        self.layout1()
        code, out, err = self.migrate()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("- W001 (Skeleton): not chosen", out)

    def test_a_backlog_that_holds_text_but_no_item_is_refused_not_deleted(self):
        self.layout1(backlog_md="# Backlog\n\nW001 Skeleton: not a heading\n")
        before = self.tree()
        code, out, err = self.migrate("--apply")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.tree(), before)
        self.assertTrue(os.path.exists(self.where("project", "backlog.md")))


if __name__ == "__main__":
    unittest.main()
