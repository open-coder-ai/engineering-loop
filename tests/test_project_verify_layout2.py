"""Tests for project_verify.py on a layout-2 split: one record per split, features and repair-N as its items."""
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write, allow_remote
from test_project_run_layout2 import ALLOWED, Layout2Case

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402

BRIEF = "# Brief\n\n## Goals\n| ID | Goal | Milestone |\n| --- | --- | --- |\n| G1 | It exports | M1 |\n"
FEATURE = "# Feature: {name}\n- After: none\n- Kind: feature\n- Goals: G1\n- Goal: {name} works.\n"


class SplitRecord(Layout2Case):
    """A split with two merged features on its project branch, an approved folder, a status and a drafted record."""

    def setUp(self):
        """Commit two features on project/release-1, approve the split and write its status and record."""
        super().setUp()
        self.folder = self.make_split("release-1")
        self.branch = "project/release-1"
        self.git("checkout", "-q", "-b", self.branch)
        write(self.repo, "src/alpha.py", "x = 1\n")
        self.alpha = self.commit("alpha")
        write(self.repo, "src/beta.py", "y = 1\n")
        self.beta = self.commit("beta")
        origin = tempfile.TemporaryDirectory()
        self.addCleanup(origin.cleanup)
        self.git("init", "-q", "--bare", origin.name)
        allow_remote(origin.name)
        self.git("remote", "add", "origin", origin.name)
        self.git("push", "-q", "origin", self.branch)
        self.ctx_ = self.ctx("release-1")
        project_run.load_preflight(self.ctx_)
        self.set_status()
        self.draft()

    def make_split(self, name, features=("alpha", "beta")):
        """Write a split whose brief names a goal and whose features name it, approved as check_backlog approves."""
        folder = self.split(name, features=features, approved=())
        write(folder, "brief.md", BRIEF)
        self.approve_split(folder, features)
        return folder

    def approve_split(self, folder, features):
        """Write the split's approval.json and each feature's approval.json for what is on disk now."""
        files = {key: check_backlog.sha256(os.path.join(folder, key)) for key in ("brief.md", "preflight.md", "split.md")}
        write(folder, "approval.json", json.dumps({"approved_by": "person:alice", "approved_at": "then",
                                                   "files": files}))
        content = loop_paths.approved_content(os.path.join(folder, "approval.json"))
        for feature in features:
            path = write(folder, f"{feature}/feature.md", FEATURE.format(name=feature))
            self.approve(folder, feature, content, {"feature.md": check_backlog.sha256(path)})

    def set_status(self, **items):
        """Write status.json: both features merged on the line of the split's branch, unless an entry is replaced."""
        entries = {"alpha": {**project_run.new_item(), "state": "merged", "commit": self.alpha, "spec": "alpha"},
                   "beta": {**project_run.new_item(), "state": "merged", "commit": self.beta, "spec": "beta"},
                   **items}
        status = self.driver_status(self.ctx_, items=entries, delivered_tip=self.beta)
        write(self.folder, "status.json", json.dumps(status))

    def draft(self, folder=None):
        """Write the record the driver would write now, with the verifier's judgement filled in; commit the specs."""
        folder = folder or self.folder
        status = project_verify.read_status(folder)
        commands = [(command, "ok") for command in project_run.suite_of(self.ctx_, status)]
        text = project_verify.build(folder, self.repo, commands)
        text = text.replace(f"| cannot tell | {project_verify.NOT_YET} |", "| pass | checked |")
        write(folder, project_verify.RECORD, text.replace("not yet checked", "none"))
        self.save()

    def save(self):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "change", "--allow-empty", repo=self.specs)

    def record(self):
        """Return the record's text."""
        with open(os.path.join(self.folder, project_verify.RECORD), encoding="utf-8") as handle:
            return handle.read()

    def check(self, folder=None):
        """Run project_verify.py check on a split; return (exit code, output)."""
        code, out, err = run_script("project_verify.py", "check", folder or self.folder, "--repo", self.repo)
        return code, out + err

    def refused(self, text):
        """Assert that the check refuses with a line holding the text."""
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(text, out)


class Record(SplitRecord):
    """The record of a split stands for that split's branch, approval, lock and features."""

    def test_the_record_of_a_split_is_in_the_split_and_the_check_passes(self):
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "project-verify.md")))

    def test_the_header_holds_the_approved_content_of_the_split_and_the_branch_head(self):
        content = loop_paths.approved_content(os.path.join(self.folder, "approval.json"))
        header = project_verify.stamp_lines(self.folder, self.repo)
        self.assertIn(f"Commit verified: {self.beta}", header)
        self.assertIn(f"Approval: sha256 {content}", header)
        self.assertIn("Items: 2 · Merged: 2", header)

    def test_every_goal_lists_the_features_that_name_it(self):
        self.assertIn("| G1 | It exports | alpha, beta |", self.record())

    def test_the_item_table_has_a_row_for_each_feature(self):
        rows = project_verify.rows_of(self.record(), "Every item")
        self.assertEqual([(cells[0], cells[1]) for cells in rows], [("alpha", "merged"), ("beta", "merged")])

    def test_a_project_folder_that_is_laid_out_in_splits_names_no_record_and_cannot_be_checked(self):
        code, out = self.check(self.project)
        self.assertEqual(code, 2, out)
        self.assertIn("give the folder of the split", out)

    def test_a_feature_approved_and_missing_from_the_status_is_found(self):
        status = project_verify.read_status(self.folder)
        write(self.folder, "status.json", json.dumps({**status, "items": {"alpha": status["items"]["alpha"]}}))
        self.save()
        self.refused("status.json: beta is in the approved backlog but is not listed.")

    def test_a_name_that_is_no_feature_and_no_repair_item_is_found(self):
        status = project_verify.read_status(self.folder)
        status["items"]["R001"] = {**project_run.new_item(), "state": "failed", "reason": "x"}
        write(self.folder, "status.json", json.dumps(status))
        self.save()
        self.refused("R001 is not in the approved backlog and is not a repair item (repair-1, repair-2, ...)")

    def test_a_repair_item_is_accepted_beside_the_features(self):
        status = project_verify.read_status(self.folder)
        status["items"]["repair-1"] = {**project_run.new_item(), "state": "failed", "reason": "red"}
        write(self.folder, "status.json", json.dumps(status))
        self.draft()
        code, out = self.check()
        self.assertNotIn("repair", out.replace("repair item (repair-1", ""), out)
        self.assertEqual(code, 0, out)

    def test_a_split_whose_status_names_another_branch_is_found(self):
        self.git("push", "-q", "origin", f"{self.branch}:refs/heads/project/release-2")
        status = project_verify.read_status(self.folder)
        write(self.folder, "status.json", json.dumps({**status, "branch": "project/release-2"}))
        self.save()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("status.json names the branch project/release-2, and the split release-1 delivers to "
                      "project/release-1", out)

    def test_an_edited_split_document_after_approval_is_found(self):
        write(self.folder, "brief.md", BRIEF + "\nMore.\n")
        self.save()
        self.refused("project approval: brief.md was changed after approval")

    def test_a_record_that_is_not_committed_is_found(self):
        write(self.folder, "project-verify.md", self.record() + "\n")
        self.refused("project-verify.md is not committed in the specs repo as it is on disk")

    def test_a_feature_run_summary_that_is_not_committed_is_found(self):
        status = project_verify.read_status(self.folder)
        status["items"]["alpha"]["guard_scan"] = {"outcome": "off"}
        write(self.folder, "status.json", json.dumps(status))
        write(self.folder, "alpha/run-summary.md", "# Run summary alpha\n")
        self.draft()
        write(self.folder, "alpha/run-summary.md", "# Run summary alpha\n\nedited\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("alpha's run-summary.md is not committed in the specs repo as it is on disk", out)


class FeatureApprovals(SplitRecord):
    """Each feature's own approval is judged by the record's check, not only the split's."""

    def test_a_feature_edited_after_its_approval_is_found(self):
        write(self.folder, "alpha/feature.md", FEATURE.format(name="alpha") + "- Size: S\n")
        self.save()
        self.refused("feature alpha: its approval no longer stands: feature.md was changed after approval")

    def test_a_feature_approved_against_other_split_documents_is_found(self):
        path = os.path.join(self.folder, "alpha", "approval.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        write(self.folder, "alpha/approval.json", json.dumps({**record, "split_content": "0" * 64}))
        self.save()
        self.refused("feature alpha: its approval no longer stands: it was approved with split documents")

    def test_a_listed_feature_with_no_approval_is_found_and_an_unlisted_draft_is_not(self):
        write(self.folder, "draft/feature.md", FEATURE.format(name="draft"))
        self.save()
        self.assertEqual(self.check()[0], 0)
        os.remove(os.path.join(self.folder, "beta", "approval.json"))
        self.save()
        self.refused("feature beta: the status lists it but it has no approval.json")


class TwoSplits(SplitRecord):
    """Two splits of one project each have a record of their own, and one's change never breaks the other's."""

    def setUp(self):
        """Add a second split with the same feature names, and its own record."""
        super().setUp()
        self.other = self.make_split("release-2", features=("gamma",))

    def test_each_split_writes_its_record_in_its_own_folder(self):
        self.assertTrue(os.path.isfile(os.path.join(self.folder, "project-verify.md")))
        self.assertFalse(os.path.exists(os.path.join(self.other, "project-verify.md")))
        self.assertFalse(os.path.exists(os.path.join(self.project, "project-verify.md")))

    def test_a_change_to_the_other_split_leaves_this_record_standing(self):
        write(self.other, "brief.md", BRIEF + "\nChanged.\n")
        write(self.other, "gamma/feature.md", FEATURE.format(name="gamma") + "- Size: S\n")
        self.save()
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))

    def test_the_other_split_with_no_status_cannot_be_checked(self):
        code, out = self.check(self.other)
        self.assertEqual(code, 2, out)
        self.assertIn("status.json", out)


if __name__ == "__main__":
    unittest.main()
