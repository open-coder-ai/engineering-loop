"""The READMEs say what the code does: the preflight probe in the stage tables, and the merge policy's conditions."""
import os
import re
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import merge_policy  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READMES = [os.path.join(ROOT, "README.md"), os.path.join(ROOT, "plugins", "engineering-loop", "README.md")]


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def section(text, heading):
    """Return the text under a '## heading' up to the next '## ' heading."""
    return re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## )", text, re.M | re.S).group(1)


class StageTables(unittest.TestCase):
    """The preflight row names the model session check 11 starts, and when it is skipped."""

    def test_the_preflight_row_names_the_probe_and_its_skips(self):
        for path in READMES:
            row = next(line for line in read(path).splitlines() if line.startswith("| 8 | Preflight |"))
            agents = row.split("|")[5]
            self.assertNotEqual(agents.strip(), "none", path)
            for needle in ("probe agent (check 11)", "paid and counted like an item session", "skipped at `finish`",
                           "no agent tool is on PATH", "#project-driver-project_runpy"):
                self.assertIn(needle, agents, path)


class MergePolicySection(unittest.TestCase):
    """The plugin README's merge-policy section lists the conditions merge_policy.py checks, and no others."""

    def setUp(self):
        """Read the section."""
        self.text = section(read(READMES[1]), "Merge policy")

    def test_no_condition_the_code_does_not_check_is_listed(self):
        for stale in ("Verification check", "Verification app", "enforce_admins", "`strict`", "merge queue rule",
                      "says `Merge policy: auto`;", "bypass"):
            self.assertNotIn(stale, self.text)

    def test_each_condition_the_code_checks_is_listed(self):
        for needle in ("Item merges: auto", "approval.json", "on a loop branch", "git-hooks install",
                       "hook-seen.json", "last 12 hours", "at least one status check on the project branch",
                       "--pr-only", "merge-policy.md"):
            self.assertIn(needle, self.text)

    def test_the_rule_file_and_the_section_agree_auto_is_only_for_an_item(self):
        rule = read(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "merge-policy.md"))
        self.assertIn('"auto" is only ever the answer for an item into its project', rule)
        self.assertIn("or for a run that is not an item of a project, it says `pr-only`", self.text)

    def test_the_dead_settings_parts_are_gone_from_the_code(self):
        self.assertFalse(hasattr(merge_policy, "POLICY"))
        answer = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "contexts": ["ci"]}}}
        self.assertEqual(merge_policy.required_by_branch(answer), [("ci", None)])
        rules = [{"type": "merge_queue", "ruleset_id": 1}, {"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "ci", "integration_id": 5}]}}]
        self.assertEqual(merge_policy.required_by_rules(rules), [[("ci", 5)]])


class PermissionAndMatcherClaims(unittest.TestCase):
    """Review 3, findings 3 and 9: the docs claim no more for strict mode and the hook matcher than the vendor notes
    and the gate support."""

    DOCS = [os.path.join(ROOT, "SECURITY.md"), os.path.join(ROOT, "docs", "STANDARDS.md"), READMES[1],
            os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "gate-layers.md")]

    def test_strict_mode_is_not_described_as_the_only_grant(self):
        basis = read(os.path.join(SCRIPTS, "headless.json"))
        self.assertIn("'tools pre-approved via /permissions or permissions.allow rules' still run", basis)
        for path in self.DOCS:
            text = read(path)
            for stale in ("a tool not on it is denied", "only the listed tools and commands run",
                          "may run only the listed tools", "a call off the allow list is denied"):
                self.assertNotIn(stale, text, path)
            self.assertIn("the person's own Claude Code", text, path)

    def test_a_tool_added_to_the_matcher_is_said_to_need_a_path_extractor(self):
        self.assertEqual(loop_gate.FILE_TOOLS, ("Write", "Edit", "MultiEdit", "NotebookEdit"))
        for path in self.DOCS[:2] + self.DOCS[3:]:
            self.assertIn("path extractor", read(path), path)

    def test_strict_mode_is_experimental_and_auto_recommended(self):
        template = read(os.path.join(ROOT, "plugins", "engineering-loop", "skills", "rules", "templates",
                                     "project-preflight.md"))
        for path, text in [(path, read(path)) for path in self.DOCS] + [("template", template)]:
            self.assertRegex(text, r"[Ss]trict[^.]*experimental", path)
            self.assertRegex(text, r"[Aa]uto[^.]*recommended", path)
            self.assertNotIn("is three layers", text, path)


if __name__ == "__main__":
    unittest.main()
