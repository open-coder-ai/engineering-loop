"""What the end says of the pull request's checks: that they pass only when one has passed and none is due."""
import json
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, write
from lean_end_case import LeanCase

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_ship  # noqa: E402

PASS = "The checks on the pull request pass."
ON_PULL = "on:\n  pull_request:\n    branches: [main]\njobs: {}\n"


class Checks(LeanCase):
    """One pull request, and the rows gh gives for it."""

    def setUp(self):
        super().setUp()
        self.origin()
        self.rows = []
        write(self.repo, ".github/workflows/ci.yml", ON_PULL)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "workflow")
        self.pull = {"number": 7, "url": "https://example.com/pull/7"}

    def gh(self, argv):
        if argv[2] == "list":
            return super().gh(argv)
        fields = argv[argv.index("--json") + 1].split(",")
        rows = [{key: value for key, value in zip(("name", "bucket", "workflow"), row) if key in fields} for row in self.rows]
        return subprocess.CompletedProcess(argv, 0, json.dumps(rows), "")

    def ends(self, *rows, waited=True):
        """Return (what is said of these rows, whether the run is over), the wait for late checks done or not."""
        self.rows, self.record["pr"] = rows, {}
        said, after = lean_ship.checks(self.ctx, self.pull)
        if waited and after and "none" in self.record["pr"]:
            self.record["pr"].update(number=7, url=self.pull["url"])
            self.record["pr"]["none"]["at"] -= 120
            said, after = lean_ship.checks(self.ctx, self.pull)
        return said, not after

    def test_one_that_passed_and_none_that_runs_is_a_pass(self):
        self.record["pr"] = {"number": 7, "url": self.pull["url"]}
        self.rows = [("test", "pass", "ci"), ("deploy", "skipping", "ci"), ("DCO", "pass", "")]
        said, after = lean_ship.checks(self.ctx, self.pull)
        self.assertEqual(after, "")
        self.assertIn(PASS + " Skipped: deploy.", said)

    def test_every_check_skipped_is_no_pass(self):
        said, over = self.ends(("test", "skipping", "ci"), ("lint", "skipping", "ci"))
        self.assertTrue(over)
        self.assertNotIn(PASS, said)
        self.assertIn("Every check on the pull request was skipped, so none of them checked this change", said)

    def test_a_quick_bot_alone_is_waited_on_then_said_as_what_it_is(self):
        said, over = self.ends(("DCO", "pass", ""), waited=False)
        self.assertFalse(over)
        self.assertIn("The checks that test this change may still be due", said)
        said, over = self.ends(("DCO", "pass", ""), ("title", "skipping", ""))
        self.assertTrue(over)
        self.assertNotIn(PASS, said)
        self.assertIn("Passed so far: DCO. Nothing else has reported, though the project has workflows for a change", said)

    def test_a_check_that_reads_no_code_is_no_pass_even_as_a_workflow(self):
        for name in ("DCO", "license/cla", "CLA Assistant", "WIP", "Lint PR title", "Semantic pull request title", "labeler"):
            self.assertFalse(self.ends((name, "pass", "hygiene"), waited=False)[1], name)
        for name in ("clang-format", "claims", "test (3.12)", "CodeQL", "wiper"):
            self.assertTrue(self.ends((name, "pass", "ci"), waited=False)[1], name)

    def test_the_workflow_that_comes_late_is_waited_for(self):
        self.ends(("DCO", "pass", ""), waited=False)
        self.rows = [("DCO", "pass", ""), ("test", "pending", "ci")]
        self.record["pr"]["none"]["at"] -= 120
        said, after = lean_ship.checks(self.ctx, self.pull)
        self.assertIn("are running", said)
        self.rows = [("DCO", "pass", ""), ("test", "pass", "ci")]
        self.record["pr"].update(number=7, url=self.pull["url"])
        self.assertIn(PASS, lean_ship.checks(self.ctx, self.pull)[0])

    def test_a_project_whose_workflows_do_not_run_on_a_change_needs_none(self):
        for text in ("on:\n  push:\n    tags: ['v*']\n", "on: workflow_dispatch\n# not on pull_request\n",
                     "on:\n  push:\n    branches:\n      - main\n", "on: workflow_dispatch\njobs:\n  push:\n    steps: []\n"):
            write(self.repo, ".github/workflows/ci.yml", text)
            said, over = self.ends(("ci/build", "pass", ""))
            self.record["pr"].update(number=7, url=self.pull["url"])
            self.assertEqual((over, self.record["pr"]["ci"]), (True, "passed"), said)
        for text in ("on: [push, workflow_dispatch]\n", "on:\n  push:\n  workflow_dispatch:\njobs: {}\n", "on:\n  - push\n",
                     "on:\n- push\n", "on:\n  push:\n    paths: [src]\n", "on: # why\n  push:\njobs: {}\n", "'on': push\n", "on: {pull_request: {}}\n"):
            write(self.repo, ".github/workflows/ci.yml", text)
            self.assertFalse(self.ends(("ci/build", "pass", ""), waited=False)[1], text)

    def test_one_that_failed_is_a_failure_whatever_else_there_is(self):
        self.assertIn("A check failed", self.ends(("DCO", "fail", ""), ("test", "skipping", "ci"))[0])

    def test_the_words_have_no_open_slot(self):
        for name, text in lean_end.words().items():
            if name.startswith("ci_"):
                self.assertNotIn("__", lean_end.fill(name, names="a"), name)
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".github")))


if __name__ == "__main__":
    unittest.main()
