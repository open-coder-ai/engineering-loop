"""Tests for the cap on features running at once in a split (EL-PAR): project_step.py run --max-parallel."""
import os
import sys
import time
import unittest

from helpers import SCRIPTS
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_step_claim  # noqa: E402


class Cap(unittest.TestCase):
    """The check itself, with the live runs given."""

    def check(self, live, cap=None, item="gamma"):
        """Run the check with these live runs and an optional cap in the context."""
        ctx = {} if cap is None else {"max_parallel": cap}
        original = project_run.live_runs
        project_run.live_runs = lambda status, ctx=None: list(live)
        try:
            project_step_claim.check_parallel(ctx, {}, item)
        finally:
            project_run.live_runs = original

    def test_the_default_is_three_features_at_once(self):
        self.assertEqual(project_step_claim.DEFAULT_PARALLEL, 3)
        self.check(["alpha", "beta"])
        with self.assertRaises(project_run.NotNow) as caught:
            self.check(["alpha", "beta", "delta"])
        self.assertIn("3 features are running", str(caught.exception))
        self.assertIn("alpha, beta, delta", str(caught.exception))

    def test_a_set_cap_replaces_the_default_and_must_be_a_positive_number(self):
        self.check(["alpha", "beta", "delta"], cap=4)
        with self.assertRaises(project_run.NotNow):
            self.check(["alpha"], cap=1)
        for bad in (0, -1):
            with self.assertRaises(project_run.Refused):
                self.check([], cap=bad)


class CapOfRealRuns(StepLayout2):
    """A live feature session fills a cap of one: the next run waits, then starts once it has ended."""

    def wait_for(self, names, limit=60):
        """Wait until the stand-in agent of each named feature has started."""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if all(os.path.exists(os.path.join(self.tmp, "started-" + name)) for name in names):
                return
            time.sleep(0.1)
        self.fail("the sessions did not start")

    def test_a_second_feature_is_refused_at_a_cap_of_one_and_runs_after_the_first_ends(self):
        self.started()
        self.plan(alpha="hang_until", beta="merge")
        first = self.start_process("run", "--feature", "alpha", "--max-parallel", "1", split=False)
        try:
            self.wait_for(("alpha",))
            got, out, err = self.step("run", "--feature", "beta", "--max-parallel", "1", split=False)
            self.assertEqual(got, 2, out + err)
            self.assertIn("1 features are running (alpha)", err)
            self.assertEqual(self.status()["items"]["beta"]["state"], "ready")
            open(os.path.join(self.tmp, "go"), "w").close()
            first.communicate(timeout=120)
        finally:
            first.kill()
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")
        self.ok("tip")
        self.ok("run", "--feature", "beta", "--max-parallel", "1", split=False)
        self.assertEqual(self.status()["items"]["beta"]["state"], "merged")

    def test_two_ready_features_start_together_at_the_default_cap(self):
        self.started()
        self.plan(alpha="hang_until", beta="hang_until")
        first, second = (self.start_process("run", "--feature", name, split=False) for name in ("alpha", "beta"))
        try:
            self.wait_for(("alpha", "beta"))
            self.assertEqual(sorted(self.status()["runs"]), ["alpha", "beta"])
            open(os.path.join(self.tmp, "go"), "w").close()
            for process in (first, second):
                process.communicate(timeout=120)
        finally:
            for process in (first, second):
                process.kill()


if __name__ == "__main__":
    unittest.main()
