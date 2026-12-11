"""Tests for preflight.py in layout 2: the checks read a split's folder, its approval and its own settings file."""
import argparse
import os
import sys
import unittest

from helpers import SCRIPTS, RepoCase, write
from test_check_backlog_layout2 import DOCUMENTS, build_project, run

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402


class Layout2(RepoCase):
    """A production repo and a specs repo holding a layout-2 project with a split of valid documents."""

    def setUp(self):
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.split = build_project(self.specs, project=os.path.basename(self.repo))
        self.args = argparse.Namespace(repo=self.repo, specs=self.specs, gh="gh", agent=None, agent_command=None,
                                       timeout=60)

    def context(self, *words):
        """Return the context the checks read, as the command line builds it."""
        return preflight.build_context(self.args, list(words))

    def approve(self, *extra):
        """Approve the split as a person."""
        code, out = run("approve", self.split, "--by", "Pat", *extra)
        self.assertEqual(code, 0, out)


class Context(Layout2):
    """build_context finds the split and the two settings files."""

    def test_the_only_project_split_is_found_and_its_settings_are_its_own(self):
        ctx = self.context()
        self.assertEqual(ctx["folder"], self.split)
        self.assertEqual(ctx["settings"], os.path.join(self.project, "engineering-loop.md"))
        self.assertEqual(ctx["run_settings"], os.path.join(self.split, "engineering-loop.md"))
        self.assertIn("project/release-1", ctx["pre"])

    def test_a_split_named_on_the_command_line_is_the_one_read(self):
        other = build_project(self.specs, "bugs", project=os.path.basename(self.repo),
                              **{"preflight.md": DOCUMENTS["preflight.md"].replace("release-1", "bugs")})
        self.assertEqual(self.context(other)["folder"], other)
        self.assertEqual(self.context(self.split)["folder"], self.split)

    def test_two_project_splits_and_no_name_is_refused_naming_both(self):
        build_project(self.specs, "bugs", project=os.path.basename(self.repo))
        with self.assertRaises(preflight.CouldNot) as caught:
            self.context()
        self.assertIn("2 project splits (bugs, release-1)", str(caught.exception))

    def test_a_single_split_is_not_a_project_split(self):
        write(self.specs, f"{os.path.basename(self.repo)}/solo/split.md", "kind: single\n")
        self.assertEqual(self.context()["folder"], self.split)

    def test_an_unreadable_split_file_is_could_not_and_not_a_traceback(self):
        write(self.split, "split.md", "kind: weird\n")
        with self.assertRaises(preflight.CouldNot) as caught:
            self.context()
        self.assertIn("must hold a line 'kind: project' or 'kind: single'", str(caught.exception))

    def test_no_project_split_is_refused(self):
        write(self.specs, f"{os.path.basename(self.repo)}/solo/split.md", "kind: single\n")
        os.remove(os.path.join(self.split, "split.md"))
        with self.assertRaises(preflight.CouldNot) as caught:
            self.context()
        self.assertIn("holds 0 project splits (none)", str(caught.exception))


class Approval(Layout2):
    """Check 1 and check 13 on a split."""

    def test_approval_passes_when_the_documents_match_and_fails_when_one_changed(self):
        self.approve()
        self.assertEqual(preflight.check_approval(self.context())[0], "pass")
        write(self.split, "rules.md", DOCUMENTS["rules.md"] + "\nA new line.\n")
        status, message = preflight.check_approval(self.context())
        self.assertEqual(status, "fail")
        self.assertIn("rules.md was changed after approval", message)

    def test_a_feature_added_or_approved_does_not_change_what_check_1_reads(self):
        self.approve()
        write(self.split, "extra-one/feature.md", "# Feature: extra-one\n- After: none\n")
        self.assertEqual(preflight.check_approval(self.context())[0], "pass")
        self.approve("--features", "project-skeleton,lock-key")
        self.assertEqual(preflight.check_approval(self.context())[0], "pass")

    def test_the_budget_lines_are_read_from_the_splits_settings_file(self):
        self.approve()
        status, message = preflight.check_budget(self.context())
        self.assertEqual((status, "match preflight.md" in message), ("pass", True), message)
        os.remove(os.path.join(self.split, "engineering-loop.md"))
        status, message = preflight.check_budget(self.context())
        self.assertEqual(status, "fail")
        self.assertIn(os.path.join(self.split, "engineering-loop.md"), message)

    def test_a_budget_line_only_the_project_file_holds_is_not_the_splits(self):
        self.approve()
        os.replace(os.path.join(self.split, "engineering-loop.md"), os.path.join(self.project, "engineering-loop.md"))
        self.assertEqual(preflight.check_budget(self.context())[0], "fail")


if __name__ == "__main__":
    unittest.main()
