"""Tests for the layout-2 gate's approval rule and the spec.md the run's own spec stage wrote (L2-FIX-1)."""
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import gate_rules  # noqa: E402
import loop_paths  # noqa: E402

ADDED = "feature approval: alpha/spec.md was added after approval"


class OwnSpec(unittest.TestCase):
    """A split with one feature approved without a spec.md, and a status that says whether the run wrote its own."""

    def setUp(self):
        """Approve a split and its feature the way `approve` hashes them, with no spec.md in the feature."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.split = os.path.join(os.path.realpath(tmp.name), "release-1")
        self.folder = os.path.join(self.split, "alpha")
        write(self.split, "split.md", "kind: project\n")
        write(self.split, "brief.md", "brief\n")
        files, _ = check_backlog.tracked_files(self.split)
        write(self.split, "approval.json", json.dumps({"approved_by": "person:alice", "approved_at": "then",
                                                       "files": files}))
        write(self.folder, "feature.md", "the feature\n")
        files, _ = check_backlog.feature_files(self.folder)
        write(self.folder, "approval.json", json.dumps({
            "feature": "alpha", "files": files, "by": "person:alice", "at": "then",
            "split_content": loop_paths.approved_content(os.path.join(self.split, "approval.json"))}))
        self.status(True)

    def status(self, own):
        """Write the split's status with alpha's own_spec flag."""
        write(self.split, "status.json", json.dumps({"items": {"alpha": {"own_spec": own}}}))

    def test_1_the_spec_the_runs_own_stage_wrote_is_not_a_finding(self):
        write(self.folder, "spec.md", "the run's spec\n")
        self.assertEqual(gate_rules.rule_project_approved2(self.folder), [])

    def test_2_a_spec_when_own_spec_is_not_set_stays_refused(self):
        write(self.folder, "spec.md", "someone's spec\n")
        self.status(False)
        self.assertEqual(gate_rules.rule_project_approved2(self.folder).count(ADDED + ". A person approves and "
                                                                              "commits the feature; park it."), 1)

    def test_3_another_added_file_stays_refused_beside_the_spec(self):
        write(self.folder, "spec.md", "the run's spec\n")
        write(self.folder, "ref/extra.md", "unlisted\n")
        found = gate_rules.rule_project_approved2(self.folder)
        self.assertEqual(len(found), 1)
        self.assertIn("ref/extra.md was added after approval", found[0])

    def test_4_a_changed_approved_file_stays_refused_beside_the_spec(self):
        write(self.folder, "spec.md", "the run's spec\n")
        write(self.folder, "feature.md", "changed\n")
        found = gate_rules.rule_project_approved2(self.folder)
        self.assertEqual(len(found), 1)
        self.assertIn("feature.md was changed after approval", found[0])


if __name__ == "__main__":
    unittest.main()
