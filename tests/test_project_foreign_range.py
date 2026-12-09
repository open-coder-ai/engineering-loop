"""A commit on the project branch that no driver delivered needs a person; one a driver delivered does not."""
import json
import os
import subprocess
import sys
import time

from helpers import SCRIPTS
from step_layout2 import StepLayout2


class ForeignRange(StepLayout2):
    """Real step processes against a branch another feature's driver, or no driver, moved."""

    def accept(self):
        """Run a person's accept (the person markers are in the environment)."""
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_run.py"), "accept", "--repo", self.repo,
                               "--specs", self.specs, "--split", self.SPLIT], capture_output=True, text=True,
                              env=self.env, check=False, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_feature_another_real_driver_delivered_first_is_caught_up_with_no_person_step(self):
        self.started()
        self.plan(alpha="hang_until", beta="merge")
        first = self.start_process("run", "--feature", "alpha", split=False)
        try:
            for _ in range(100):
                if os.path.exists(os.path.join(self.tmp, "started-alpha")):
                    break
                time.sleep(0.1)
            self.ok("run", "--feature", "beta", split=False)  # beta's own driver delivers while alpha's session waits
            open(os.path.join(self.tmp, "go"), "w").close()
            first.communicate(timeout=120)
        finally:
            first.kill()
        self.assertEqual(self.status()["items"]["alpha"]["reason"], "project branch moved")
        self.plan()
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        status = self.status()
        self.assertEqual((status["items"]["alpha"]["state"], status["items"]["beta"]["state"]), ("merged", "merged"))
        self.assertEqual(status.get("outside") or [], [])

    def test_a_raw_commit_parks_the_catch_up_and_a_persons_accept_lets_the_rerun_deliver(self):
        self.started()
        self.plan(alpha="raw_moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertEqual(self.status()["items"]["alpha"]["reason"], "project branch moved")
        self.assertTrue(self.status()["outside"])
        self.plan()
        self.ok("resume")
        self.ok("tip")
        out = self.ok("run", "--feature", "alpha", split=False, code=2)  # the catch-up does not clear it
        self.assertIn("no driver delivered", out)
        self.assertNotEqual(self.status()["items"]["alpha"]["state"], "merged")
        path = os.path.join(self.project, self.SPLIT, "status.json")  # a person reads the range, removes it, accepts
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        status["outside"] = []
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(status, handle, indent=2)
        self.accept()
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")
