"""The full path from the spec to an open pull request, walked with made-up agents past the real hooks: a finding whose
test goes into a locked file, a locked test corrected, a failed verify and its fix task, an evidence answer, a pin
test, a tests folder that is no package and a test that was red before."""
import os
import unittest

from full_walk import FIX_TASK, PLAN, FullWalk

FAILED = "tests/test_top.py: test_r2_below_one | not shown | top.py 17 | fail | top(\"a\", \"x\") raises TypeError"
PASSED = "tests/test_top_number.py: test_r2_a_word | {ran} | top.py 17 | pass | "


class Walk(FullWalk):
    """One run in three parts. Each test walks to its part without asking the gate, whose hook is a process of its own
    for every line, and asks it for each line of its part."""

    def to_the_first_commit(self):
        """Spec, plan and the first task, whose review finds a wrong behaviour."""
        self.start()
        self.spec()
        self.assertIn("plan challenger: skipped", self.plan())
        self.baseline()
        self.first_task()

    def to_the_fix(self):
        """A verify that fails one requirement, and the fix task it orders, with a locked test that was wrong."""
        self.verified(1, FAILED, 2)
        self.assertIn("fix task T02: verify failed R2", self.plan(PLAN + FIX_TASK, ("T01", "T02")))
        self.fix_task()

    def to_the_pull_request(self):
        """The branch review, a verify that passes, and ship."""
        self.branch_review()
        self.verified(2, PASSED, 3)
        self.py("verify_checkout.py", "clean CHECKOUT")
        self.ship()

    def walked(self, *parts):
        """Walk these parts, the last one past the gate; assert each line of it is one a text or a program prints."""
        for part in parts:
            self.asks_the_gate, self.typed = part == parts[-1], []
            part()
        self.assertEqual(self.unprinted(), [])

    def test_a_findings_test_reaches_its_locked_file_and_the_task_its_commit(self):
        self.walked(self.to_the_first_commit)

    def test_a_failed_verify_orders_a_fix_task_that_is_built(self):
        self.walked(self.to_the_first_commit, self.to_the_fix)

    def test_the_next_verify_passes_and_the_run_ends_with_an_open_pull_request(self):
        self.walked(self.to_the_first_commit, self.to_the_fix, self.to_the_pull_request)
        with open(os.path.join(self.top, "run-summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("PR open #7", summary)
        self.assertIn("- Verify: pass", summary)


if __name__ == "__main__":
    unittest.main()
