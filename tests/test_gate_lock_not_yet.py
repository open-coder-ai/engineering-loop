"""LOCK-FP-1: a test an earlier feature locked, whose delivery this branch does not hold yet, is not a missing file.

R3e: two features of one split. A merged into the project branch and was project-added after B was cut, so B's checkout
lacks A's test. The pre-tool hook must let B bring the project branch in and push; every other absence stays refused.
"""
import hashlib
import json
import os
import sys

import test_gate_layout2 as layout2
from helpers import (
    SCRIPTS,
    write,
)

sys.path.insert(0, SCRIPTS)
import check_tests_locked

LOCKED = "tests/test_locked.py"
TEXT = "locked\n"
NOT_FILE = "is no longer a regular file"
DIFFERS = "differs from the project tests lock"
MERGE = "git merge origin/project/release-1"
PUSH = "git push origin loop/csv-export"


class NotYetHere(layout2.Layout2Base):
    """A delivered and project-added feature (login) that the checked feature (csv-export) was cut before."""

    approve_split, approve_feature = layout2.ItemRun.approve_split, layout2.ItemRun.approve_feature
    item, check, lock_split = layout2.ItemRun.item, layout2.ItemRun.check, layout2.ItemRun.lock_split
    LOCKED = LOCKED

    def setUp(self):
        """Run B's item as ItemRun does, deliver A's test, record it as the driver does, and give B a commit."""
        super().setUp()
        self.approve_split()
        self.approve_feature()
        write(self.mine_folder, "item.json", json.dumps(self.item(), indent=2, sort_keys=True) + "\n")
        self.commit_specs("item")
        self.git("push", "-q", "origin", "main:refs/heads/project/release-1")
        self.git("fetch", "-q", "origin", repo=self.mine)
        write(self.theirs, LOCKED, TEXT)
        self.git("add", "-A", repo=self.theirs)
        self.git("commit", "-q", "-m", "login: its test", repo=self.theirs)
        self.delivered = self.git("rev-parse", "HEAD", repo=self.theirs)
        self.git("push", "-q", "origin", "HEAD:refs/heads/project/release-1", repo=self.theirs)
        self.lock_split()
        self.record(self.delivered)
        write(self.mine, "src/feature.py", "x = 1\n")
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "csv-export: work", repo=self.mine)
        self.git("fetch", "-q", "origin", repo=self.mine)

    def record(self, commit, state="merged"):
        """Write the driver's status.json for the delivered feature, and commit the specs repo."""
        write(self.split, "status.json", json.dumps({"items": {self.THEIRS: {
            "state": state, "spec": self.THEIRS, "commit": commit, "base": None}}}) + "\n")
        self.commit_specs("status")

    def hook(self, command):
        """Return the hook's refusal reason for a shell command of B's session, or '' when the hook lets it by."""
        return (self.answer("Bash", {"command": command}, session=self.mine) or {}).get("permissionDecisionReason", "")

    def catch_up(self):
        """Bring the project branch in, as the item session does, and return the merge commit."""
        self.git("merge", "-q", "--no-edit", "origin/project/release-1", repo=self.mine)
        return self.git("rev-parse", "HEAD", repo=self.mine)

    def test_the_catch_up_merge_and_the_push_of_a_branch_cut_before_the_delivery_pass(self):
        self.assertFalse(os.path.exists(os.path.join(self.mine, LOCKED)))
        self.assertEqual(self.hook(MERGE), "")
        self.assertEqual(self.hook(PUSH), "")
        self.assertEqual(self.check("push", head="HEAD"), [])

    def said(self, needle, **kwargs):
        """Say whether a commit check of B's checkout names the needle."""
        return any(needle in line for line in self.check(**kwargs))

    def push_refusal(self):
        """Return the hook's refusal for the push of B's branch as it is committed now."""
        return self.hook(PUSH)

    def test_once_the_delivery_is_in_this_branch_deleting_the_test_is_refused(self):
        self.catch_up()
        self.assertEqual(self.push_refusal(), "")
        self.git("rm", "-q", LOCKED, repo=self.mine)
        self.git("commit", "-q", "-m", "drop it", repo=self.mine)
        self.assertIn(NOT_FILE, self.push_refusal())

    def test_once_the_delivery_is_in_this_branch_renaming_the_test_is_refused(self):
        self.catch_up()
        self.git("mv", LOCKED, "tests/test_renamed.py", repo=self.mine)
        self.git("commit", "-q", "-m", "rename it", repo=self.mine)
        self.assertIn(NOT_FILE, self.push_refusal())

    def test_changing_the_locked_test_without_an_approved_correction_is_refused(self):
        self.catch_up()
        write(self.mine, LOCKED, "edited\n")
        self.git("commit", "-q", "-a", "-m", "edit it", repo=self.mine)
        self.assertIn(DIFFERS, self.push_refusal())

    def test_a_different_file_in_the_place_of_the_test_is_refused_before_the_delivery_too(self):
        write(self.mine, LOCKED, "mine\n")
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "its own", repo=self.mine)
        self.assertIn(DIFFERS, self.push_refusal())

    def test_a_merge_that_brings_the_project_branch_in_and_deletes_the_test_is_refused(self):
        self.git("merge", "-q", "--no-commit", "--no-ff", "origin/project/release-1", repo=self.mine)
        self.git("rm", "-q", "-f", LOCKED, repo=self.mine)
        self.assertTrue(self.said(NOT_FILE), self.check())  # the commit the merge is about to make
        self.assertIn(NOT_FILE, self.hook("git commit -m merge"))
        self.git("commit", "-q", "-m", "merge", repo=self.mine)
        self.assertIn(NOT_FILE, self.push_refusal())  # and the commit it made

    def test_the_merge_that_keeps_the_test_passes_at_push(self):
        self.catch_up()
        self.assertEqual(self.push_refusal(), "")

    def test_a_claim_of_not_yet_here_is_refused_when_the_test_was_here_under_another_commit(self):
        write(self.mine, LOCKED, TEXT)  # the item's test reached this branch by another commit than the recorded one
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "the same test, under another commit", repo=self.mine)
        self.git("rm", "-q", LOCKED, repo=self.mine)
        self.git("commit", "-q", "-m", "drop it", repo=self.mine)
        self.assertNotEqual(self.git("merge-base", self.delivered, "HEAD", repo=self.mine), self.delivered)
        self.assertIn(NOT_FILE, self.push_refusal())

    def test_a_recorded_commit_that_cannot_be_read_is_refused(self):
        for commit in ("a" * 40, "not a commit", None, self.delivered[:12]):
            self.record(commit)
            self.assertIn(NOT_FILE, self.push_refusal(), commit)
            self.assertIn(NOT_FILE, self.hook(MERGE), commit)

    def test_an_item_that_is_not_recorded_as_merged_is_refused(self):
        self.record(self.delivered, state="running")
        self.assertIn(NOT_FILE, self.push_refusal())
        write(self.split, "status.json", "{}\n")
        self.commit_specs("no record")
        self.assertIn(NOT_FILE, self.push_refusal())

    def test_one_item_that_has_reached_this_branch_is_enough_to_refuse(self):
        write(self.split, "tests-lock.json", json.dumps({"changes": [], "tasks": {
            self.THEIRS: {"files": {LOCKED: hashlib.sha256(TEXT.encode()).hexdigest()}},
            "other": {"files": {LOCKED: hashlib.sha256(TEXT.encode()).hexdigest()}}}}) + "\n")
        self.commit_specs("two items lock it")
        self.assertIn(NOT_FILE, self.push_refusal())

    def problems(self, head=None):
        """Return the project lock's findings for B's checkout, as verify-lock reports them."""
        return check_tests_locked.project_lock_problems(self.mine, self.split, head, self.MINE)

    def test_the_project_lock_check_passes_before_the_catch_up_and_after_it_and_not_after_the_test_is_dropped(self):
        self.assertEqual((self.problems(), self.problems("HEAD")), ([], []))
        self.catch_up()
        self.assertEqual((self.problems(), self.problems("HEAD")), ([], []))
        self.git("rm", "-q", LOCKED, repo=self.mine)
        self.assertTrue(any(NOT_FILE in line for line in self.problems()))  # the working tree
        self.git("commit", "-q", "-m", "drop it", repo=self.mine)
        self.assertTrue(any(NOT_FILE in line for line in self.problems("HEAD")))  # the commit
