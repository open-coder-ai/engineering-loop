"""A failed verify and failed CI runs on the quick path: what gets a fix round, and where the run stops."""
import unittest

from quick_walk import Walk


class Failures(Walk):
    """The rounds a run gets before it goes to the person."""

    def fail(self, spec):
        """Verify with one requirement failing; return what `sealed` says."""
        out = self.q("verify")
        self.agent(out, "verifier-agent", "written",
                   lambda _: self.rewrite(spec, "verify.md", self.table(spec, fail=("R2",))))
        return self.q("sealed", code=1)

    def test_a_failed_verify_gets_one_fix_round_and_never_reaches_a_pull_request(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        out = self.fail(spec)
        self.assertIn("fix only the failing rows", out)
        self.assertNotIn("plan stage", out)
        self.run_printed(self.q("ship"), "git push")
        again = self.q("ship", code=1)
        self.assertIn("fix only the failing rows", again)  # ship says what sealed says
        self.assertNotIn("gh pr create", again)
        out = self.fail(spec)
        self.assertIn("Second failed verify", out)
        self.assertNotIn("Send the same builder", out)

    def test_three_ci_rounds_then_the_run_stops(self):
        self.approved()
        for attempt in (1, 2, 3):
            self.assertIn("Start engineering-loop:implementer-agent", self.q("ci", "--run-id", str(attempt)))
        out = self.q("ci", "--run-id", "4", code=1)
        self.assertIn("Three CI rounds are used", out)
        self.assertNotIn("Start engineering-loop", out)


if __name__ == "__main__":
    unittest.main()
