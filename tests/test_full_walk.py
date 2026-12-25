"""The full path from the spec to an open pull request, walked with made-up agents past the real hooks: a finding whose
test goes into a locked file, a locked test corrected, a failed verify and its fix task, an evidence answer, a pin
test, a tests folder that is no package and a test that was red before."""
import os
import unittest

from full_walk import FIX_TASK, PLAN, FullWalk

FAILED = "tests/test_top.py: test_r2_below_one | not shown | top.py 17 | fail | top(\"a\", \"x\") raises TypeError"
PASSED = "tests/test_top_number.py: test_r2_a_word | {ran} | top.py 17 | pass | "


class Walk(FullWalk):
    """One run: every line goes past the gate's hook, and is one a text or a program prints."""

    def test_the_run_reaches_its_open_pull_request(self):
        self.start()
        self.spec()
        self.assertIn("plan challenger: skipped", self.plan())
        self.baseline()
        self.first_task()  # its review finds a wrong behaviour, whose test goes into the locked file
        self.verified(1, FAILED, 2)
        self.assertIn("fix task T02: verify failed R2", self.plan(PLAN + FIX_TASK, ("T01", "T02")))
        self.fix_task()  # its locked test was wrong and is corrected
        self.branch_review()
        self.verified(2, PASSED, 3)
        self.py("verify_checkout.py", "clean CHECKOUT")
        self.ship()
        with open(os.path.join(self.top, "run-summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("PR open #7", summary)
        self.assertIn("- Verify: pass", summary)
        self.assertEqual(self.unprinted(), [])
        self.assertEqual(self.sh("git -C SPECS status --porcelain -- SPEC").strip(), "")


if __name__ == "__main__":
    unittest.main()
