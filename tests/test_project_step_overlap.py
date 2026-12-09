"""Tests for the overlap call sites of project_step.py: tip, before each delivery and finish (design 4.6)."""
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, write
from test_project_step import WRAPPER
from step_layout2 import StepLayout2


class Overlap(StepLayout2):
    """A split whose features are seeded to change the same file on origin."""

    def seed(self, feature, name="shared.txt", text=None):
        """Push a branch loop/<feature> that adds one file to the default branch, then come back to main."""
        self.git("checkout", "-q", "-b", f"loop/{feature}", "origin/main")
        write(self.repo, name, text or feature)
        self.commit(feature)
        self.git("push", "-q", "origin", f"loop/{feature}")
        self.git("checkout", "-q", "main")

    def overlaps(self, feature):
        """Return the overlaps field of a feature in the saved status."""
        return (self.status()["items"][feature] or {}).get("overlaps")

    def test_tip_reports_two_features_that_changed_the_same_file(self):
        """The tip step names both features and the file, and writes the overlaps field of both entries."""
        self.seed("alpha")
        self.seed("beta")
        self.ok("start")
        out = self.ok("tip")
        self.assertIn("alpha and beta", out)
        self.assertIn("shared.txt", out)
        self.assertTrue(self.overlaps("alpha"), self.status())
        self.assertTrue(self.overlaps("beta"), self.status())

    def test_finish_reports_the_overlap_and_the_record_lists_it(self):
        """The finish step prints the overlap and the record it writes holds an Overlaps section."""
        self.seed("alpha")
        self.seed("beta")
        self.started()
        out = self.ok("finish", code=1)
        self.assertIn("alpha and beta", out)
        with open(os.path.join(self.project, self.SPLIT, "project-verify.md"), encoding="utf-8") as handle:
            record = handle.read()
        self.assertIn("## Overlaps", record)
        self.assertIn("shared.txt", record)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_verify.py"), "check",
                               os.path.join(self.project, self.SPLIT), "--repo", self.repo],
                              capture_output=True, text=True, check=False, env=self.env, timeout=120)
        self.assertNotIn("Overlaps", done.stdout + done.stderr, "the record check accepts the extra section")

    def test_a_delivery_reports_the_overlap_before_it_delivers(self):
        """Feature beta is pushed with alpha's file; running alpha reports it before alpha is delivered."""
        self.seed("beta", name="alpha.txt")
        self.started()
        out = self.ok("run", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged", out)
        self.assertIn("alpha and beta", out)
        self.assertIn("alpha.txt", out)

    def test_no_overlap_changes_nothing_in_the_output_or_the_status(self):
        """Two features with different files: no overlap word anywhere and no overlaps field."""
        self.seed("alpha", name="a.txt")
        self.seed("beta", name="b.txt")
        self.ok("start")
        out = self.ok("tip")
        self.assertNotIn("overlap", out.lower())
        out += self.ok("finish", code=1)
        self.assertNotIn("overlap", out.lower())
        for name in ("alpha", "beta"):
            self.assertNotIn("overlaps", self.status()["items"][name])
        with open(os.path.join(self.project, self.SPLIT, "project-verify.md"), encoding="utf-8") as handle:
            self.assertNotIn("Overlaps", handle.read())

    def test_a_split_with_no_pushed_branch_is_silent(self):
        """Features with no branch on origin are not an overlap: nothing printed, nothing written."""
        self.ok("start")
        out = self.ok("tip")
        self.assertNotIn("overlap", out.lower())
        self.assertNotIn("overlaps", self.status()["items"]["alpha"])


FAULT = """import os
import feature_overlap
def broken(*args, **kwargs):
    raise {"RuntimeError": RuntimeError, "OSError": OSError}[os.environ["FAULT"]]("injected")
if os.environ.get("FAULT"):
    feature_overlap.compute = broken
"""


class Fault(StepLayout2):
    """A failure of the overlap check, at each of its three points, changes nothing else."""

    def setUp(self):
        """Make a step fail inside feature_overlap.compute when the FAULT variable names an exception."""
        super().setUp()
        with open(self.wrapper, encoding="utf-8") as handle:
            text = handle.read()
        write(os.path.dirname(self.wrapper), os.path.basename(self.wrapper),
              text.replace("sys.exit(project_step.main())", FAULT + "sys.exit(project_step.main())"))

    def test_a_failing_check_at_tip_is_one_line_and_the_step_goes_on(self):
        """Both kinds of failure: exit code 0, no traceback, the tip is green."""
        self.ok("start")
        for kind in ("RuntimeError", "OSError"):
            self.env["FAULT"] = kind
            got, out, err = self.step("tip")
            self.assertEqual(got, 0, out + err)
            self.assertIn("overlap: could not check (" + kind, out)
            self.assertIn("tip: green", out)
            self.assertNotIn("Traceback", err)

    def test_a_failing_check_does_not_stop_a_delivery(self):
        """The feature is delivered as without the check; only the one line is added."""
        self.started()
        self.env["FAULT"] = "OSError"
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        self.assertEqual(got, 0, out + err)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged", out + err)
        self.assertIn("overlap: could not check (OSError", out)
        self.assertNotIn("Traceback", err)

    def test_a_failing_check_at_finish_still_writes_the_record(self):
        """The record is written and the exit code is the one an unchecked finish gives."""
        self.started()
        self.env["FAULT"] = "RuntimeError"
        got, out, err = self.step("finish")
        self.assertEqual(got, 1, out + err)
        self.assertIn("overlap: could not check (RuntimeError", out)
        self.assertTrue(os.path.exists(os.path.join(self.project, self.SPLIT, "project-verify.md")))
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
