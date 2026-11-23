"""Tests for the driver's delivery of an item, run against the real loop_gate.py on a real item, with no stand-in."""
import os
import sys
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_loop_gate import VERIFY
from test_project_item import BASE, RULES, ItemRepo

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_run  # noqa: E402


class Deliver(ItemRepo):
    """An item built and verified as a run builds it, handed to deliver() with the gate the driver really runs."""

    def setUp(self):
        """Build a verified item on its branch and the context the driver would hold."""
        super().setUp()
        self.link()
        self.spec = self.item()
        self.build(self.spec, "export")
        self.patch = mock.patch.dict(os.environ, self.env)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.ctx = {**loop_paths.resolve(self.repo, self.specs), "gate_check": project_run.GATE_CHECK,
                    "cfg": {"default": "main", "suite": [f"{sys.executable} -c pass"], "hours": 1.0}}
        self.status = {"branch": BASE, "items": {"W001": {**project_run.new_item(), "state": "running",
                                                          "base": self.project_tip}}}
        self.tip = self.git("rev-parse", "HEAD")

    def deliver(self, commit=None):
        """Run deliver() for W001 and return its outcome."""
        result = {"item": "W001", "state": "merged", "commit": commit or self.tip, "reason": None}
        return project_run.deliver(self.ctx, self.status, "W001", result, self.spec)

    def project_head(self):
        """Return where the project branch is on the bare origin."""
        return self.git("ls-remote", "--heads", "origin", BASE).split()[0]

    def commit_specs(self):
        """Commit the spec folder in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "change", repo=self.specs)

    def verify_again(self):
        """Stamp and write verify.md for the current head, push the branch, commit the record, as a run does."""
        code, stamp, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        write(self.spec, "verify.md", VERIFY.replace("__STAMP__", stamp.strip()) + RULES)
        self.git("push", "-q", "origin", "HEAD")
        self.commit_specs()
        self.tip = self.git("rev-parse", "HEAD")

    def test_a_correct_item_is_delivered_by_fast_forward(self):
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)

    def test_a_forged_verify_record_that_only_names_the_commit_is_refused(self):
        write(self.spec, "verify.md", f"Commit verified: {self.tip}\n")
        self.commit_specs()
        outcome = self.deliver()
        self.assertEqual(outcome, ("failed", "loop_gate.py check merge refuses the item tip"))
        self.assertEqual(self.project_head(), self.project_tip)

    def test_an_item_that_edits_an_earlier_locked_test_is_refused(self):
        write(self.repo, "tests/test_export.py", "assert True  # loosened\n")
        self.commit(f"[{self.number}] T02: loosen the test")
        self.verify_again()
        outcome = self.deliver()
        self.assertEqual(outcome, ("failed", "loop_gate.py check merge refuses the item tip"))
        self.assertEqual(self.project_head(), self.project_tip)

    def test_a_commit_another_item_already_holds_is_refused(self):
        self.status["items"]["W000"] = {**project_run.new_item(), "state": "merged", "commit": self.tip}
        outcome = self.deliver()
        self.assertEqual(outcome[0], "failed")
        self.assertIn("is already held by W000", outcome[1])
        self.assertEqual(self.project_head(), self.project_tip)

    def test_an_item_branch_that_does_not_descend_from_the_project_tip_is_parked_when_no_base_was_kept(self):
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "later.md", "another item merged\n")
        later = self.commit("another item")
        self.git("push", "-q", "origin", f"{later}:refs/heads/{BASE}")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        self.status["items"]["W001"]["base"] = None
        self.assertEqual(self.deliver(), ("parked", "project branch moved"))
        self.assertEqual(self.project_head(), later)
