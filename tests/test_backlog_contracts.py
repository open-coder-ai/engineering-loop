"""Tests for the optional shared contracts of a split: held by the approval hash, silent when unused."""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_check_backlog_layout2 import FEATURES, Layout2, run

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402

CONTRACTS = """# Contracts: demo

## Interfaces
| ID | Name | Kind | Called by | Builds |
| --- | --- | --- | --- | --- |
| C1 | unlock | function | lock-key | project-skeleton |

## C1: unlock
- Input: phrase (text). Example: "open sesame"
- Output: the value (text). Example: "secret"
- Errors: wrong phrase. Example: raises WrongPhrase
- File: contracts/unlock.json
"""
SCHEMA = '{"type": "object"}\n'
SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")


def read(*parts):
    """Return a plugin skill file's text."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return handle.read()


class Approval(Layout2):
    """contracts.md and the files in contracts/ are part of what a person approves."""

    def setUp(self):
        super().setUp()
        self.fresh(**{"contracts.md": CONTRACTS, "contracts/unlock.json": SCHEMA})

    def verify(self, path):
        """Run verify-approval on a path as a person."""
        return run("verify-approval", path)

    def test_verify_approval_of_a_feature_walks_and_hashes_it_once(self):
        """A pass is counted from the walk that compared it, as for a project folder."""
        self.approved("project-skeleton", "lock-key")
        with mock.patch.object(check_backlog, "feature_files", wraps=check_backlog.feature_files) as walked, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(check_backlog.verify(self.feature("lock-key")), 0)
        self.assertEqual(walked.call_count, 1)
        self.assertRegex(out.getvalue(), r"pass \(\d+ file\(s\) match")

    def test_the_split_with_contracts_checks_approves_and_verifies(self):
        self.assertEqual(run("check", self.split)[0], 0)
        self.approved("project-skeleton", "lock-key")
        self.assertEqual(self.verify(self.split)[0], 0)

    def test_editing_contracts_md_after_approval_fails_verify_approval(self):
        self.approved("project-skeleton", "lock-key")
        write(self.split, "contracts.md", CONTRACTS.replace("secret", "other"))
        code, out = self.verify(self.split)
        self.assertEqual((code, "contracts.md was changed after approval" in out), (1, True), out)
        code, out = run("approve", self.split, "--by", "Pat")  # re-approving the split voids each feature, as rules.md
        self.assertEqual(code, 0, out)
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "documents are not the ones this feature was approved with" in out), (1, True), out)

    def test_editing_a_file_in_contracts_after_approval_fails_verify_approval(self):
        self.approved("project-skeleton", "lock-key")
        write(self.split, "contracts/unlock.json", '{"type": "array"}\n')
        code, out = self.verify(self.split)
        self.assertEqual((code, "contracts/unlock.json was changed after approval" in out), (1, True), out)

    def test_adding_a_file_to_contracts_after_approval_fails_verify_approval(self):
        self.approved()
        write(self.split, "contracts/extra.sql", "select 1;\n")
        code, out = self.verify(self.split)
        self.assertEqual((code, "contracts/extra.sql was added after approval" in out), (1, True), out)


class Unused(Layout2):
    """With no contracts.md nothing changes, and the skill text says so."""

    def test_a_split_with_no_contracts_md_checks_exactly_as_before(self):
        before = run("check", self.split)
        self.assertEqual(before[0], 0, before)
        self.assertNotIn("contract", before[1].lower())
        code, out = run("check", self.feature("lock-key"))
        self.assertEqual(code, 0, out)

    def test_a_contracts_line_in_a_feature_is_not_a_fault_with_no_contracts_md(self):
        lock = FEATURES["lock-key"].replace("- Size:", "- Contracts: C1\n- Size:")
        self.fresh(features={**FEATURES, "lock-key": lock})
        self.assertEqual(run("check", self.split)[0], 0)
        self.assertEqual(run("check", self.feature("lock-key"))[0], 0)


class Text(unittest.TestCase):
    """The agents' text applies the contract checks only when contracts.md exists."""

    def test_the_challenger_checks_contracts_only_when_the_file_exists(self):
        text = read("idea-to-pr", "agents", "backlog-challenger-agent.md")
        self.assertIn("(only when `contracts.md` exists", text)
        blocking, notes = text[text.index("10. **Contracts"):text.index("11. **Format")].split("Notes, never blocking:")
        for phrase in ("build the same interface or entity with no contract", "no example", "contradicts a row",
                       "`Contracts:` line that names"):
            self.assertIn(phrase, blocking)
        for phrase in ("Areas `api` or `data` and no `Contracts:` line", "no feature names"):
            self.assertIn(phrase, notes)
            self.assertNotIn(phrase, blocking)

    def test_item_mode_changes_nothing_without_contracts_and_never_edits_them(self):
        text = read("rules", "project-mode.md")
        self.assertIn("Without a\n  `contracts.md`, or with `Contracts: none`, no step of an item run changes", text)
        self.assertIn("The run never edits `contracts.md`", text)

    def test_the_templates_carry_the_line_and_the_two_sections(self):
        self.assertIn("- Contracts: [", read("rules", "templates", "project-backlog.md"))
        template = read("rules", "templates", "project-contracts.md")
        for heading in ("## Data model", "## Interfaces", "## C1:"):
            self.assertIn(heading, template)

    def test_intake_asks_for_only_what_two_features_share(self):
        text = read("idea-to-pr", "references", "shared-contracts.md")
        self.assertIn("only what two or more features share goes in", text)


if __name__ == "__main__":
    unittest.main()
