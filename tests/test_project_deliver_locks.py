"""Tests for RD: the driver keeps each item's first locked test hashes in its own record, outside the specs repo, and
deliver() parks an item whose tests lock changed (an amended lock commit, a self-approved change) until a person has
looked; run against the real deliver(), gate and tests lock script."""
import hashlib
import json
import os
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_project_deliver import DeliverCase, shell_of

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
import project_run  # noqa: E402
from helpers import person_only  # noqa: E402
from seal_helpers import approve_for  # noqa: E402

TEST = "tests/test_export.py"


class LockedItem(DeliverCase):
    """W001 built, its test locked (DeliverCase) in the specs repo's last commit; the driver's record is in memory."""

    def lock(self, task, *extra, env=None):
        """Run check_tests_locked.py lock for the item's test, as the build skill does."""
        approve_for(self, self.spec, self.repo, extra, env=self.env)
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", task, "--also", TEST,
                                    "--repo", self.repo, *extra, env=env or self.env)
        self.assertEqual(code, 0, out + err)

    def session_ended(self):
        """Do what the driver does when an item session ends: record the item lock's hashes."""
        project_run.record_item_lock(self.ctx, self.spec)

    def lock_path(self):
        """Return the item's tests lock file."""
        return os.path.join(self.spec, "tests-lock.json")

    def loosen(self):
        """Weaken the locked test on the item branch."""
        write(self.repo, TEST, "assert True  # loosened\n")
        self.commit(f"[{self.number}] T01 tests: loosened")

    def lock_digest(self):
        """Return the sha256 of the item lock in its spec folder."""
        with open(self.lock_path(), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()

    def approve_change(self, approver):
        """Loosen the test and record the change with a reason and the given approver, then verify again."""
        self.loosen()
        self.lock("T01", "--reason", "the test was wrong", "--approved-by", approver,
                  env={**self.env, **shell_of(approver)})
        self.verify_again()

    def parked(self, *words):
        """Run deliver(), require it to park with each word in its reason, and the project branch not to move."""
        outcome = self.deliver()
        self.assertEqual(outcome[0], "parked", outcome)
        for word in words:
            self.assertIn(word, outcome[1])
        self.assertEqual(self.project_head(), self.project_tip)
        return outcome[1]


class Deliver(LockedItem):
    """deliver() with the item's own tests lock."""

    def test_an_item_with_an_unchanged_lock_is_delivered(self):
        self.session_ended()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)

    def test_an_amended_lock_commit_after_a_hand_rewritten_lock_parks_the_item(self):
        self.session_ended()  # the first session ends with the test locked at its first hash
        self.loosen()
        with open(self.lock_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        data["tasks"]["T01"]["files"][TEST] = check_tests_locked.digest(self.repo, TEST)
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")  # a hand edit
        self.git("add", "--", self.lock_path(), repo=self.specs)
        self.git("commit", "-q", "--amend", "--no-edit", repo=self.specs)
        self.verify_again()
        self.assertEqual(check_tests_locked.changed_in_history(self.spec), [])  # the specs history shows one hash
        reason = self.parked("not the first one the driver recorded", TEST, "a person must look")
        where = "--repo PATH [--split SPLIT]"
        self.assertIn(f"a person runs project_run.py unpark --item W001 {where}, then project_step.py resume or "
                      f"project_run.py resume (the committed lock's sha256 {self.lock_digest()})", reason)
        self.assertNotIn("<", reason)

    def test_a_rewritten_lock_history_parks_the_item_with_no_driver_record(self):
        self.loosen()  # the strong test stays in the item's commits; the lock is rewritten to the weak one
        with open(self.lock_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        data["tasks"]["T01"]["files"][TEST] = check_tests_locked.digest(self.repo, TEST)
        write(self.spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")  # a hand edit
        self.git("add", "--", self.lock_path(), repo=self.specs)
        self.git("commit", "-q", "--amend", "--no-edit", repo=self.specs)
        self.verify_again()
        self.parked("not the file as the item first committed it (tests/test_export.py)")

    def test_the_committed_lock_is_judged_not_the_copy_in_the_folder(self):
        with open(self.lock_path(), "rb") as handle:
            clean = handle.read()
        self.approve_change("reviewer-agent")  # committed with its change record
        with open(self.lock_path(), "wb") as handle:
            handle.write(clean)  # the folder copy shows no change, uncommitted
        self.parked("records 1 change(s) to a locked test")

    def test_a_change_approved_by_reviewer_agent_parks_the_item(self):
        self.approve_change("reviewer-agent")
        self.parked("records 1 change(s) to a locked test", "approved by reviewer-agent", "a person must look")

    @person_only
    def test_a_change_approved_by_a_person_name_parks_the_item_too(self):
        self.session_ended()
        self.approve_change("person:owner")
        self.parked("approved by person:owner", "not the first one the driver recorded")

    def test_a_change_a_person_accepted_in_status_merges(self):
        self.session_ended()
        self.approve_change("reviewer-agent")
        self.status["items"]["W001"]["tests_accepted"] = self.lock_digest()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)

    @person_only
    def test_an_acceptance_of_another_lock_still_parks(self):
        self.session_ended()
        self.approve_change("person:owner")  # an agent's approval no longer parks (B1); a person's still does
        self.status["items"]["W001"]["tests_accepted"] = "0" * 64
        self.parked("records 1 change(s)")

    def test_a_recorded_test_dropped_from_the_lock_parks_the_item(self):
        self.session_ended()
        write(self.spec, "tests-lock.json", json.dumps({"changes": [], "tasks": {}}) + "\n")  # a hand edit
        self.commit_specs()
        self.verify_again()
        self.parked("no longer in the lock", TEST)

    def test_a_deleted_lock_parks_the_item(self):
        self.session_ended()
        os.remove(self.lock_path())
        self.commit_specs()
        self.verify_again()
        self.parked("no longer in the lock", "the item has no committed tests lock")


class Unlocked(LockedItem):
    """deliver() with a test file no tests lock holds (locking is an instruction to the session)."""

    def test_an_item_that_adds_an_unlocked_test_beside_its_locked_one_parks(self):
        write(self.repo, "tests/test_more.py", "assert True  # never locked\n")
        self.commit(f"[{self.number}] T01: more")
        self.verify_again()
        reason = self.parked("no tests lock holds (tests/test_more.py)")
        self.assertNotIn("test_export.py", reason)

    def test_an_item_that_locks_every_test_it_adds_merges(self):
        write(self.repo, "tests/test_more.py", "assert True  # locked\n")
        self.commit(f"[{self.number}] T02 tests: more")
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T02", "--also",
                                    "tests/test_more.py", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)


class NeverLocked(LockedItem):
    """An item whose session never locked its tests: no tests-lock.json at all."""

    locks_tests = False

    def test_an_item_with_no_tests_lock_that_adds_a_test_parks(self):
        self.assertFalse(os.path.exists(self.lock_path()))
        self.parked("adds or changes test files no tests lock holds (tests/test_export.py)",
                    "has no committed tests lock")


class Record(LockedItem):
    """The driver's record of the first locked hashes, kept in its hash record file in the loop home."""

    def setUp(self):
        """Give the driver its hash record file."""
        super().setUp()
        self.ctx["state"] = os.path.join(self.home, "project-run", "demo.state.json")

    def test_the_first_hash_is_kept_when_a_later_session_ends(self):
        first = check_tests_locked.locked_files(check_tests_locked.load_lock(self.spec))[TEST]
        self.session_ended()
        self.approve_change("reviewer-agent")
        self.session_ended()
        with open(self.ctx["state"], encoding="utf-8") as handle:
            kept = json.load(handle)[project_run.ITEM_LOCKS]
        self.assertEqual(kept, {os.path.basename(self.spec): {TEST: first}})

    def test_a_record_rewritten_under_the_driver_stops_it(self):
        self.session_ended()
        with open(self.ctx["state"], encoding="utf-8") as handle:
            state = json.load(handle)
        state[project_run.ITEM_LOCKS] = {}
        write(os.path.dirname(self.ctx["state"]), os.path.basename(self.ctx["state"]), json.dumps(state))
        with self.assertRaises(project_run.Refused):
            self.deliver()
        self.assertEqual(self.project_head(), self.project_tip)

    @person_only
    def test_a_new_driver_reads_the_record_from_disk(self):
        self.session_ended()
        self.ctx.pop(project_run.ITEM_LOCKS)  # as after a resume
        self.approve_change("person:owner")  # no agent-approved chain explains the hash (B1)
        self.parked("not the first one the driver recorded")


if __name__ == "__main__":
    unittest.main()
