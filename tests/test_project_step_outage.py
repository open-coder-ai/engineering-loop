"""A brief origin outage at `run` is a retry, not a stop that waits on a person (review C-P2, finding 1)."""
import os
import sys

from helpers import SCRIPTS
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_step_clone  # noqa: E402


class Outage(StepLayout2):
    """The origin is moved away for one run and put back, in a split started and tip-checked green."""

    def away(self):
        """Move the origin away; return a function that puts it back."""
        gone = self.origin + ".away"
        os.rename(self.origin, gone)
        return lambda: os.rename(gone, self.origin)

    def test_a_fetch_failure_at_run_is_a_retry_and_the_next_run_needs_no_person(self):
        """The run is refused for now, nothing is recorded as the split's stop, and a run after it goes through."""
        self.started()
        back = self.away()
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        back()
        self.assertEqual(got, 2, out + err)
        self.assertNotIn("a person", out + err)
        status = self.status()
        self.assertFalse(status.get("stopped"), status.get("stopped"))
        self.assertEqual(status["items"]["alpha"]["state"], "ready")
        self.plan(alpha="merge")
        self.ok("run", "--feature", "alpha", split=False)  # no resume between: nothing stopped the split
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")


    def test_a_clone_failure_is_a_retry_and_leaves_no_folder(self):
        """A clone from an origin that is away is refused for now (NotNow), with nothing left behind."""
        folder = os.path.join(self.tmp, "work", "alpha")
        back = self.away()
        try:
            with self.assertRaises(project_step_clone.run.NotNow) as caught:
                project_step_clone.plain_clone(self.origin, folder)
        finally:
            back()
        self.assertIn("no person is needed", str(caught.exception))
        self.assertFalse(os.path.lexists(folder))
        self.assertIsNone(loop_paths.driver_checkout(folder))
        self.assertEqual(os.listdir(os.path.dirname(folder)), [])
