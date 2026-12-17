"""F-644-1: a park that needs no approval is the lead's to resume; a stop that needs a person (an approval park, the
`Stop after` brake) is lifted only by the person: an agent's plain `project_step.py resume` is refused, and its
`resume --lift-stop` runs only with the person's grant. A person's own terminal is unchanged."""
import os
import sys
from unittest import mock

from helpers import SCRIPTS, write  # noqa: F401
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
from helpers import person_only  # noqa: E402

AGENT = {"CLAUDECODE": "1", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": "", person_step.SESSION_ENV: "s-1"}
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}


class PersonHold(StepLayout2):
    """The lead (an agent's shell) and the person (their own terminal) run the same steps."""

    def as_(self, who, *argv, split=False):
        """Run one step with the markers of an agent or a person; return (exit code, output)."""
        before = dict(self.env)
        self.env.update(who)
        try:
            got, out, err = self.step(*argv, split=split)
        finally:
            self.env.clear()
            self.env.update(before)
        return got, out + err

    def crash_three(self):
        """Fail the three features: the `Stop after 3` stop is recorded at the third."""
        self.started()
        self.plan(alpha="crash", beta="crash", gamma="crash")
        codes = [self.step("run", "--feature", name, split=False)[0] for name in self.FEATURES]
        self.assertEqual(codes, [1, 1, 1])

    def test_a_park_that_needs_no_approval_is_resumed_and_retried_by_the_lead(self):
        self.started()
        self.plan(alpha="forge_moved")
        self.assertEqual(self.step("run", "--feature", "alpha", split=False)[0], 1)
        stop = self.status()["stopped"]
        self.assertTrue(stop["needs"].startswith("the lead: project_step.py resume, then project_step.py retry"), stop)
        self.assertFalse(stop.get("person"), stop)
        self.assertEqual(self.as_(AGENT, "resume")[0], 0)
        self.plan(alpha="merge")
        self.assertEqual(self.as_(AGENT, "retry", "--feature", "alpha")[0], 0)
        self.assertEqual(self.as_(AGENT, "tip", split=True)[0], 0)
        self.assertEqual(self.as_(AGENT, "run", "--feature", "alpha")[0], 0)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_the_stop_after_brake_refuses_an_agents_plain_resume_and_an_ungranted_flag(self):
        self.crash_three()
        got, out = self.as_(AGENT, "resume")
        self.assertEqual(got, 2, out)
        self.assertIn("--lift-stop", out)
        self.assertEqual(self.status()["streak"], 3)
        got, out = self.as_(AGENT, "resume", "--lift-stop")
        self.assertEqual(got, 2, out)
        self.assertEqual(self.status()["streak"], 3)

    def test_the_stop_after_brake_is_lifted_by_the_flag_with_the_persons_grant(self):
        self.crash_three()
        words = self.argv("resume", "--lift-stop", split=False)[2:]
        with mock.patch.dict(os.environ, AGENT):
            person_step.write_grant("project_step.py", words, os.getcwd(), "project_step.py resume --lift-stop",
                                    "toolu_1", "s-1")
        got, out = self.as_(AGENT, "resume", "--lift-stop")
        self.assertEqual(got, 0, out)
        self.assertEqual(self.status()["streak"], 0)

    @person_only
    def test_a_persons_own_terminal_lifts_the_brake_with_a_plain_resume_as_before(self):
        self.crash_three()
        got, out = self.as_(PERSON, "resume")
        self.assertEqual(got, 0, out)
        self.assertEqual(self.status()["streak"], 0)

    def test_the_flag_is_a_persons_step_for_the_hook_and_a_plain_resume_is_not(self):
        flagged = person_step.step_of(["python", "project_step.py", "resume", "--lift-stop"])
        self.assertEqual(flagged[0], "project_step.py")
        self.assertIsNone(person_step.step_of(["python", "project_step.py", "resume"]))
