"""The lock and the gate's merge rule across an amendment (design G-2): a re-pin moves neither.

An amendment changes the split's approved content and so a later feature's item.json. The project tests lock does not
read the approval, and the gate judges item.json against the approvals as committed: a post-amend feature's tip passes
`loop_gate.py check merge`, and a feature whose item.json names the old approval is still refused.
"""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, seal, write

import test_gate_layout2 as base
from test_loop_gate import SPEC, VERIFY
from test_project_item import RULES

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402


class AcrossAnAmendment(base.Layout2Base):
    """The first feature merged under approval 1 with a locked test; the split is then approved again and another runs."""

    LOCKED = base.ItemRun.LOCKED
    approve_split, approve_feature, item = base.ItemRun.approve_split, base.ItemRun.approve_feature, base.ItemRun.item
    lock_split = base.ItemRun.lock_split

    def setUp(self):
        """Approve and reserve the first feature, lock its test, record it merged; the tests then amend."""
        super().setUp()
        self.approve_split()
        self.approve_feature()
        write(self.mine_folder, "item.json", json.dumps(self.item(), indent=2, sort_keys=True) + "\n")
        self.commit_specs("item")
        self.git("push", "-q", "origin", "main:refs/heads/project/release-1")
        for checkout in (self.mine, self.theirs):
            self.git("fetch", "-q", "origin", repo=checkout)
        write(self.mine, self.LOCKED, "locked\n")
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "an earlier feature's test", repo=self.mine)
        self.lock_split()
        write(self.split, "status.json", json.dumps({"items": {self.MINE: {"state": "merged"}}}))
        self.commit_specs("alpha merged")
        self.first = loop_paths.approved_content(os.path.join(self.split, "approval.json"))

    def amend(self, reserved=None):
        """Approve the split again after an edit, approve the second feature against it and reserve its item.json.

        The item.json names the new approval, or `reserved` (the approval a stale one would name).
        """
        write(self.split, "amendments.md", "## A1: a goal\n")
        write(self.split, "brief.md", "a brief with a second goal\n")
        write(self.theirs_folder, "spec.md", SPEC)  # the feature's own spec is one of its approved files
        self.approve_split(by="Someone Else")
        self.approve_feature(self.theirs_folder)
        content = loop_paths.approved_content(os.path.join(self.split, "approval.json"))
        item = {"feature": self.THEIRS, "base": f"project/{self.SPLIT}", "split_content": reserved or content,
                "feature_content": loop_paths.approved_content(os.path.join(self.theirs_folder, "approval.json"))}
        write(self.theirs_folder, "item.json", json.dumps(item, indent=2, sort_keys=True) + "\n")
        self.commit_specs("amended, item reserved")
        return content, item

    def merge_check(self):
        """Return the gate's findings for the second feature's tip at the merge event, after its delivery is complete."""
        self.git("push", "-q", "-f", "origin", "HEAD:refs/heads/project/release-1", repo=self.mine)  # the locked test is on it
        self.git("fetch", "-q", "origin", repo=self.theirs)
        self.git("checkout", "-q", "-B", f"loop/{self.THEIRS}", f"origin/project/{self.SPLIT}", repo=self.theirs)
        write(self.theirs, "tests/test_export.py", "assert export() == 1\n")
        write(self.theirs, "src/export.py", "def export(): return 1\n")
        self.git("add", "-A", repo=self.theirs)
        self.git("commit", "-q", "-m", f"[{self.THEIRS}] T01: export", repo=self.theirs)
        self.git("push", "-q", "-u", "origin", f"loop/{self.THEIRS}", repo=self.theirs)
        code, stamp, err = run_script("verify_record.py", "stamp", self.theirs_folder, "--repo", self.theirs,
                                      env=self.env)
        self.assertEqual(code, 0, err)
        write(self.theirs_folder, "verify.md", VERIFY.replace("__STAMP__", stamp.strip()) + RULES)
        seal(self.theirs_folder)
        self.commit_specs("the feature's record")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "CLAUDE_PROJECT_DIR": self.theirs}):
            return loop_gate.check(self.theirs, "merge", target=f"project/{self.SPLIT}")

    def test_the_project_lock_reports_nothing_before_and_after_the_amend(self):
        self.assertEqual(check_tests_locked.project_lock_problems(self.mine, self.split), [])
        self.amend()
        self.assertEqual(check_tests_locked.project_lock_problems(self.mine, self.split), [])
        write(self.mine, self.LOCKED, "edited\n")  # and it still sees an edited locked test
        self.assertTrue(check_tests_locked.project_lock_problems(self.mine, self.split))

    def test_a_post_amend_features_tip_passes_the_real_merge_check(self):
        self.amend()
        self.assertEqual(self.merge_check(), [])

    def test_a_feature_reserved_under_the_old_approval_is_still_refused(self):
        self.amend(reserved=self.first)
        found = self.merge_check()
        self.assertTrue(any("split_content is not the approved content" in line for line in found), found)


if __name__ == "__main__":
    unittest.main()
