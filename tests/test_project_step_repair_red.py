"""REPAIR-FIX (cloud S3, B1b): a red tip registers a repair feature in a split, and `run --feature repair-1` gets as
far as its session: the repair item's folder is made before item.json is written into it."""
import os
import subprocess
import unittest

from step_layout2 import StepLayout2

BROKEN = "BROKEN"

class Breaker:
    """A mixin for a StepLayout2 case: it can push a file the stand-in suite refuses to the project branch."""

    def break_the_branch(self):
        """Push a commit that makes the stand-in suite (check.py) fail to the project branch on the origin."""
        other = os.path.join(self.tmp, "breaker")
        subprocess.run(["git", "clone", "-q", self.origin, other], check=True, capture_output=True)
        for words in (["checkout", "-q", "project/" + self.SPLIT], ["config", "user.name", "T"],
                      ["config", "user.email", "t@example.com"]):
            subprocess.run(["git", *words], cwd=other, check=True, capture_output=True)
        with open(os.path.join(other, BROKEN), "w", encoding="utf-8") as handle:
            handle.write("x")
        for words in (["add", "-A"], ["commit", "-q", "-m", "break"], ["push", "-q", "origin",
                                                                       "project/" + self.SPLIT]):
            subprocess.run(["git", *words], cwd=other, check=True, capture_output=True)

class RedTip(Breaker, StepLayout2):
    """A started split whose project branch holds a file the suite refuses."""

    def test_a_red_tip_registers_a_repair_feature_and_its_run_reaches_the_session(self):
        self.ok("start")
        self.break_the_branch()
        said = self.ok("tip", code=1)
        self.assertIn("repair item repair-1 registered", said)
        self.plan(**{"repair-1": "merge"})
        got, out, err = self.step("run", "--feature", "repair-1", split=False)
        self.assertNotIn("FileNotFoundError", out + err)
        self.assertNotIn("internal error", out + err)
        self.assertNotIn("internal error", str(self.status().get("stopped")))
        self.assertIn("session repair-1", self.events_text())
        self.assertTrue(os.path.isfile(os.path.join(self.project, self.SPLIT, "repair-1", "item.json")))
        # the stand-in session does not remove the broken file, so its delivery is judged and the suite fails on it
        self.assertEqual(got, 1, out + err)
        self.assertEqual(self.status()["items"]["repair-1"]["state"], "failed")
        self.assertIn("the suite fails on the item tip", self.status()["items"]["repair-1"]["reason"])

if __name__ == "__main__":
    unittest.main()
