"""C-S n5 and n6: the exit contract of project_step.py names every exit 1, and the `Stop after` stop is an exit 1."""
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_project_step import StepHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_step  # noqa: E402
import project_step_steps  # noqa: E402


class RedTip(StepHarness):
    """A red tip exits 1 without a stop, and the contract says so: the lead reads exit 1 by its text."""

    def test_a_red_tip_exits_1_with_no_stop_and_the_exit_contract_names_it(self):
        self.set_plan({"W001": "break", "R001": "repair"})
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001", code=1)
        said = self.ok("tip", code=1)
        self.assertIn("tip: red; repair item R001 registered", said)
        self.assertNotIn("stopped:", said)
        self.assertIn("red tip", project_step.EXITS)
        self.assertIn("no stop", project_step.EXITS)
        self.assertEqual(self.status()["stopped"], None)

    def test_the_contract_still_names_a_stop_a_refusal_and_an_interrupt(self):
        for words in ("0 done", "1 stopped (the stop is named)", "2 refused", "130 interrupted"):
            self.assertIn(words, project_step.EXITS)


class StopAfterLoad(unittest.TestCase):
    """load() raises the `Stop after` stop as a stop (exit 1) and a refusal for any other stopped project (exit 2)."""

    CTX = {"cfg": {"stop_after": 3}}

    def load(self, **status):
        """Run load() on a status read as given; check_project and the streak words are the real ones."""
        base = {"stopped": None, "streak": 0, "approval": {}}
        with mock.patch.object(project_run, "reopen_project", return_value={**base, **status}), \
                mock.patch.object(project_run, "check_project"):
            return project_step_steps.load(dict(self.CTX), None)

    def test_a_recorded_brake_is_a_stop_that_names_what_a_person_does(self):
        reason = f"{project_run.STREAK_WORDS} 3 failed or parked features (a, b, c)"
        with self.assertRaises(project_run.Stopped) as caught:
            self.load(stopped={"reason": reason, "needs": "a person to run resume --lift-stop"}, streak=3)
        self.assertEqual((caught.exception.reason, caught.exception.needs, caught.exception.person),
                         (reason, "a person to run resume --lift-stop", True))

    def test_a_streak_at_the_number_with_no_recorded_stop_is_the_same_stop(self):
        with mock.patch("project_run_stop.counted", return_value=["a", "b", "c"]):
            with self.assertRaises(project_run.Stopped) as caught:
                self.load(streak=3, items={})
        self.assertTrue(caught.exception.reason.startswith(project_run.STREAK_WORDS), caught.exception.reason)
        self.assertTrue(caught.exception.person)

    def test_a_streak_below_the_number_loads_and_stops_nothing(self):
        self.assertEqual(self.load(streak=2)["streak"], 2)
        self.assertEqual(self.load(streak=0)["streak"], 0)

    def test_any_other_stopped_project_is_still_a_refusal_not_a_stop(self):
        with self.assertRaises(project_run.NotNow) as caught:
            self.load(stopped={"reason": "the budget is spent", "needs": "a person"})
        self.assertNotIsInstance(caught.exception, project_run.Stopped)


if __name__ == "__main__":
    unittest.main()
