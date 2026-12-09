"""A project base ref moved without a delivery parks the item at delivery, whichever way it was moved."""
import os

from helpers import write
from test_project_deliver import DeliverCase
from test_project_item import BASE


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
        with open(self.ref_file(), "w", encoding="utf-8") as handle:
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
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(self.project_tip, text)
        with open(path, "w", encoding="utf-8") as handle:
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
