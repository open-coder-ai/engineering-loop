"""Tests for the final-record and preflight review fixes: status-aware suite, CRLF identity, pull_request types."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import project_verify  # noqa: E402

CASE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder")


def git(folder, *args):
    """Run git in a folder and return its output."""
    return subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True, text=True).stdout


class StatusAwareSuite(unittest.TestCase):
    """Finding 8: the command table is checked against the suite the driver runs for this status."""

    def problems(self, merged):
        """Return the command-table findings for a record holding only the unit-test row."""
        with tempfile.TemporaryDirectory() as inner:
            with open(os.path.join(CASE, "preflight.md"), encoding="utf-8") as handle:
                text = handle.read().replace("Integration tests: `none`",
                                             "Integration tests: `integration-test` after the skeleton item")
            with open(os.path.join(inner, "preflight.md"), "w", encoding="utf-8") as handle:
                handle.write(text)
            record = ("## Commands run (real output)\n| Command | Result | Notes |\n| --- | --- | --- |\n"
                      "| `python -m unittest discover -s tests` | pass | |\n")
            status = {"items": {"W001": {"state": "merged" if merged else "pending"}}}
            try:
                found = project_verify.judged_problems(record, inner, status)
            except Exception as error:  # the other tables need the full folder; only the command rows matter here
                self.fail(f"judged_problems raised {error!r}")
            return [line for line in found if line.startswith("commands run")]

    def test_a_suite_enabled_after_the_skeleton_is_required_once_an_item_merged(self):
        found = self.problems(merged=True)
        self.assertEqual(len(found), 1)
        self.assertIn("integration-test", found[0])

    def test_it_is_not_required_before_any_item_merged(self):
        self.assertEqual(self.problems(merged=False), [])


class CommittedByIdentity(unittest.TestCase):
    """Finding 9: committed means git's blob id, not raw bytes."""

    def test_crlf_checkout_is_committed_and_an_edit_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            git(folder, "init", "-q")
            git(folder, "config", "core.autocrlf", "true")
            git(folder, "config", "user.name", "t")
            git(folder, "config", "user.email", "t@example.com")
            path = os.path.join(folder, "record.md")
            with open(path, "wb") as handle:
                handle.write(b"ready\r\n")
            git(folder, "add", "record.md")
            git(folder, "commit", "-q", "-m", "x")
            self.assertTrue(project_verify.is_committed(folder, "record.md"))
            with open(path, "wb") as handle:
                handle.write(b"edited\r\n")
            self.assertFalse(project_verify.is_committed(folder, "record.md"))
            self.assertFalse(project_verify.is_committed(folder, "missing.md"))


class PullRequestTypes(unittest.TestCase):
    """Finding 10: the CI check reads pull_request types."""

    def verdict(self, on):
        """Return the types problem of a workflow with the given on: block."""
        return preflight.types_problem(f"name: ci\non:\n{on}jobs: {{}}\n")

    def test_closed_only_fails(self):
        self.assertIn("closed", self.verdict("  pull_request:\n    types: [closed]\n"))

    def test_opened_and_synchronize_passes(self):
        self.assertIsNone(self.verdict("  pull_request:\n    types: [opened, synchronize]\n"))

    def test_no_types_passes(self):
        self.assertIsNone(self.verdict("  pull_request:\n    branches: [main]\n"))

    def test_block_list_and_target_event(self):
        self.assertIsNone(self.verdict("  pull_request_target:\n    types:\n      - reopened\n"))
        self.assertIn("labeled", self.verdict("  pull_request_target:\n    types:\n      - labeled\n"))

    def test_unreadable_types_are_not_a_pass(self):
        self.assertEqual(self.verdict("  pull_request:\n    types: ${{ vars.T }}\n"), "unreadable")
