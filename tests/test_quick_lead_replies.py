"""The quick path's stage commands never take a refused, missing or out-of-date review as clean (fixture: quick_walk.py)."""
import os
import unittest

from helpers import write
from quick_walk import CLEAN, CODE, Walk, read


class Replies(Walk):
    """What a reviewer returned, and what the run takes from it."""

    def test_a_refused_or_missing_review_is_never_read_as_clean(self):
        spec = self.approved()
        self.build(spec)
        check = ("check-task", "--tests", "Ran 1 test in 0.001s OK")
        self.agent(self.q(*check), "reviewer-agent", "Looks good to me, nothing to report.")
        out = self.q("review", code=2)
        self.assertIn("REFUSED: nothing saved", out)
        saved = os.path.join(spec, ".run", "handoff", "T01", "findings-review.md")
        self.assertFalse(os.path.exists(saved))
        self.assertIn("Looks good", read(spec, ".run", "reply-findings-review.md"))
        write(spec, ".run/reply-findings-review.md", CLEAN)  # written by hand: no agent returned it
        self.assertIn("REFUSED: nothing saved", self.q("review", code=2))
        self.assertFalse(os.path.exists(saved))
        out = self.q(*check)  # a second round is asked for and returns nothing
        self.assertIn("Start engineering-loop:reviewer-agent", out)
        self.assertIn("no reply of the review agent is saved", self.q("review", code=2))
        self.agent(self.q(*check), "reviewer-agent", CLEAN)
        self.assertIn("nothing blocking", self.q("review"))

    def test_verify_waits_for_the_review(self):
        spec = self.approved()
        self.build(spec)
        self.git("add", "slug.py")
        self.git("commit", "-q", "-m", "feat: slug T01 code")
        self.assertIn("review is not saved", self.q("verify", code=2))

    def test_code_changed_after_a_clean_review_is_reviewed_again(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        write(self.repo, "slug.py", CODE + "\n\ndef shout(text):\n    return text.upper()\n")
        for stage in ("review", "verify"):
            if stage == "verify":
                self.git("commit", "-q", "-am", "feat: slug shout")
            self.assertIn("changed since the review was asked: check-task again", self.q(stage, code=2), stage)
        out = self.q("check-task", "--tests", "Ran 1 test in 0.001s OK")
        self.agent(out, "reviewer-agent", CLEAN)
        self.assertIn("nothing blocking", self.q("review"))
        self.assertIn("Start engineering-loop:verifier-agent", self.q("verify"))

    def test_a_ci_fix_is_verified_without_a_new_review(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.assertIn("Start engineering-loop:implementer-agent", self.q("ci", "--run-id", "1"))
        write(self.repo, "slug.py", CODE + "# the CI fix\n")
        self.git("commit", "-q", "-am", "fix: slug")
        self.assertIn("Start engineering-loop:verifier-agent", self.q("verify"))


if __name__ == "__main__":
    unittest.main()
