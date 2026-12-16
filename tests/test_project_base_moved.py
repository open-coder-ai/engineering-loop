"""A project base ref moved without a delivery parks the item at delivery, whichever way it was moved."""
import os
import sys

from helpers import SCRIPTS, write
from test_project_deliver import DeliverCase
from test_project_item import BASE

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402


class BaseMoved(DeliverCase):
    """deliver() when the base ref read at delivery is not where the item started, in the three ways it can be written."""

    def ref_file(self):
        """Return the loose ref file of the project branch in the bare origin."""
        return os.path.join(self.bare, "refs", "heads", *BASE.split("/"))

    def older(self):
        """Return a commit the project branch passed before the item started: a tip that is an ancestor of the item."""
        return self.git("rev-parse", f"{self.project_tip}~1")

    def put_loose(self, sha):
        """Write a sha into the project branch's ref file, as a program with no git would."""
        with open(self.ref_file(), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(sha + "\n")

    def assert_parked_naming_both(self, moved_to):
        """Deliver, and expect a park whose reason names the recorded base and the base read now, in full."""
        state, reason = self.deliver()
        self.assertEqual(state, "parked")
        self.assertIn(self.project_tip, reason)
        self.assertIn(moved_to, reason)
        self.assertEqual(self.project_head(), moved_to)  # nothing was pushed over it

    def test_a_ref_file_written_into_git_refs_parks(self):
        old = self.older()
        self.put_loose(old)
        self.assert_parked_naming_both(old)

    def test_a_packed_refs_edit_parks(self):
        old = self.older()
        self.git("pack-refs", "--all", repo=self.bare)
        self.assertFalse(os.path.exists(self.ref_file()))
        path = os.path.join(self.bare, "packed-refs")
        with open(path, encoding="utf-8", newline="") as handle:  # git's own line ends, not the platform's
            text = handle.read()
        self.assertIn(self.project_tip, text)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text.replace(self.project_tip, old))
        self.assert_parked_naming_both(old)

    def test_a_replace_ref_that_makes_the_moved_ref_look_like_the_item_parks(self):
        stray = self.git("commit-tree", f"{self.tip}^{{tree}}", "-m", "stray root")
        self.put_loose(stray)
        self.git("replace", stray, self.tip)  # with replace refs read, the stray commit is the item itself
        self.assert_parked_naming_both(stray)

    def test_an_unmoved_base_delivers(self):
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)

    def test_a_base_that_only_moved_forward_by_another_delivery_is_not_parked(self):
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "later.md", "another item delivered\n")
        later = self.commit("another item")
        self.git("push", "-q", "origin", f"{later}:refs/heads/{BASE}")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        self.git("merge", "-q", "--no-edit", later)
        self.verify_again()
        self.assertIsNone(self.deliver())

    def push_foreign(self):
        """Push a commit of the item's own edits to the project branch, as an agent with a local origin could."""
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "foreign.md", "pushed by the item session, not delivered\n")
        foreign = self.commit("foreign edits")
        self.git("push", "-q", "origin", f"{foreign}:refs/heads/{BASE}")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        self.git("merge", "-q", "--no-edit", foreign)
        self.verify_again()
        return foreign

    def test_a_foreign_commit_pushed_forward_under_the_item_parks(self):
        self.status["delivered_tip"] = self.project_tip  # what the driver last delivered
        foreign = self.push_foreign()
        state, reason = self.deliver()
        self.assertEqual(state, "parked")
        self.assertIn(self.project_tip, reason)
        self.assertIn(foreign, reason)
        self.assertEqual(self.project_head(), foreign)

    def test_a_tip_the_driver_delivered_itself_is_not_parked(self):
        self.status["delivered_tip"] = self.project_tip
        self.status["items"]["W000"] = {**project_run.new_item(), "state": "merged"}
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "earlier.md", "an earlier item of this run\n")
        earlier = self.commit("earlier item")
        self.git("push", "-q", "origin", f"{earlier}:refs/heads/{BASE}")
        self.status["delivered_tip"] = earlier  # the driver delivered it and recorded that
        self.status["items"]["W001"]["base"] = earlier
        self.git("checkout", "-q", f"loop/{self.number}-export")
        self.git("merge", "-q", "--no-edit", earlier)
        self.verify_again()
        self.assertIsNone(self.deliver())

    def push_foreign_only(self):
        """Push a commit to the project branch that the item's commit does not hold."""
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "foreign.md", "pushed by the item session, not delivered\n")
        foreign = self.commit("foreign edits")
        self.git("push", "-q", "origin", f"{foreign}:refs/heads/{BASE}")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        return foreign

    def test_a_rerun_after_the_branch_moved_park_does_not_launder_the_foreign_commit(self):
        self.status["delivered_tip"] = self.project_tip
        foreign = self.push_foreign_only()
        self.assertEqual(self.deliver(), ("parked", "project branch moved"))  # the item lacks the commit
        self.git("merge", "-q", "--no-edit", foreign)  # a catch-up merges it in
        self.verify_again()
        state, reason = self.deliver()
        self.assertEqual(state, "parked")
        self.assertIn(foreign, reason)
        self.assertEqual(self.project_head(), foreign)

    def test_a_tip_check_that_already_followed_the_branch_does_not_launder_it(self):
        self.status["delivered_tip"] = self.project_tip
        foreign = self.push_foreign_only()
        project_run.note_tip(self.status, foreign)  # project_step's tip check ran first and followed the branch
        self.git("merge", "-q", "--no-edit", foreign)
        self.verify_again()
        state, reason = self.deliver()
        self.assertEqual(state, "parked")
        self.assertIn(foreign, reason)

    def test_after_a_person_removes_the_range_the_item_delivers(self):
        self.status["delivered_tip"] = self.project_tip
        foreign = self.push_foreign_only()
        project_run.note_tip(self.status, foreign)
        self.git("merge", "-q", "--no-edit", foreign)
        self.verify_again()
        self.assertEqual(self.deliver()[0], "parked")
        self.status["outside"] = []  # a person read the range, removed it from status.json and accepted
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)
