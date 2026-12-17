"""person_only: a test whose step is a person's runs in CI or a person's terminal and is skipped, in the open, under an
agent; in CI an agent among the parents fails the test, so CI never skips one without anyone knowing."""
import os
import unittest
from unittest import mock

import helpers

AGENT = "an agent, claude, is among its parent processes"


class Verdict(unittest.TestCase):
    """What a person-only test does, for each place it can run."""

    def test_a_persons_terminal_and_ci_with_no_agent_run_it(self):
        for ci in (None, "", "true"):
            self.assertEqual(helpers.person_only_verdict(agent="", ci=ci), "run")
            self.assertEqual(helpers.person_only_verdict(agent=None, ci=ci) if helpers.under_an_agent() is None
                             else "run", "run")

    def test_under_an_agent_it_is_skipped_and_in_ci_it_fails(self):
        self.assertEqual(helpers.person_only_verdict(agent=AGENT, ci=""), "skip")
        self.assertEqual(helpers.person_only_verdict(agent=AGENT, ci="false"), "skip")
        for ci in ("true", "True", "TRUE", "1", "yes", "Yes", "on", " true "):
            self.assertEqual(helpers.person_only_verdict(agent=AGENT, ci=ci), "fail", ci)
        for ci in ("", "0", "false", "no", None):
            self.assertEqual(helpers.person_only_verdict(agent=AGENT, ci="" if ci is None else ci), "skip", ci)

    def test_the_decorator_skips_with_the_reason_and_the_guard_fails_loudly(self):
        def sample(self):
            """A stand-in test."""

        with mock.patch.object(helpers, "person_only_verdict", return_value="skip"):
            skipped = helpers.person_only(sample)
        self.assertTrue(skipped.__unittest_skip__)
        self.assertEqual(skipped.__unittest_skip_why__, "person step: runs in CI or a person's terminal, not under an "
                                                        "agent")
        with mock.patch.object(helpers, "person_only_verdict", return_value="fail"):
            guarded = helpers.person_only(sample)
        with self.assertRaises(AssertionError) as caught:
            guarded(self)
        self.assertIn("CI=true must never skip it", str(caught.exception))
        with mock.patch.object(helpers, "person_only_verdict", return_value="run"):
            self.assertIs(helpers.person_only(sample), sample)

    def test_in_ci_no_person_only_test_was_skipped(self):
        if os.environ.get("CI", "").strip().lower() not in helpers.CI_VALUES:
            self.skipTest("the guard's own check: CI only")
        self.assertEqual(helpers.PERSON_ONLY_SKIPPED, [])
        self.assertIsNone(helpers.under_an_agent())


if __name__ == "__main__":
    unittest.main()
