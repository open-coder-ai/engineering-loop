"""preflight.effective_rules: the default branch's rules as GitHub reports them, from recorded answers, no network."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, stand_in

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "branch_rules")
KEY = "github.com/some-owner/reports"
FAKE_GH = """#!{python}
import json, os, sys
answers = json.loads(os.environ["FAKE_GH"])
path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "api" else ""
name = answers.get("protection" if path.endswith("/protection") else "rules")
if name is None:
    sys.stderr.write("gh: HTTP 403\\n")
    sys.exit(1)
sys.stdout.write(open(os.path.join(os.environ["FAKE_DATA"], name), encoding="utf-8").read())
"""


class EffectiveRules(RepoCase):
    """One line per rule: present, absent or unmeasured; never a verdict."""

    def setUp(self):
        """Put a stand-in gh, which serves recorded answers, in a folder of its own."""
        super().setUp()
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.gh = stand_in(tools.name, "gh", FAKE_GH)

    def lines(self, rules=None, protection=None, key=KEY):
        """Return effective_rules' lines when the stand-in gh serves these data files (None: it fails)."""
        env = {"FAKE_GH": json.dumps({"rules": rules, "protection": protection}), "FAKE_DATA": DATA}
        with mock.patch.dict(os.environ, env), mock.patch.object(preflight.loop_paths, "project_key",
                                                                 return_value=key):
            return preflight.effective_rules({"root": self.repo, "gh": [self.gh]}, "main")

    def test_every_rule_present_from_rulesets(self):
        self.assertEqual(self.lines("rules_all.json", "protection_open.json"), [
            "rule main deletion blocked: present (ruleset)",
            "rule main non-fast-forward blocked: present (ruleset)",
            "rule main pull request required: present (ruleset)",
            "rule main required status checks: present: verify (integration_id 15368; ruleset)"])

    def test_every_rule_present_from_classic_protection(self):
        self.assertEqual(self.lines("rules_none.json", "protection_all.json"), [
            "rule main deletion blocked: present (classic)",
            "rule main non-fast-forward blocked: present (classic)",
            "rule main pull request required: present (classic)",
            "rule main required status checks: present: verify (integration_id 15368; classic)"])

    def test_rulesets_and_classic_protection_combine(self):
        lines = self.lines("rules_all.json", "protection_all.json")
        self.assertEqual(lines[0], "rule main deletion blocked: present (ruleset and classic)")
        self.assertEqual(lines[3], "rule main required status checks: present: verify "
                                   "(integration_id 15368; ruleset and classic)")

    def test_every_rule_absent_when_both_sources_were_read(self):
        self.assertEqual(self.lines("rules_none.json", "protection_open.json"), [
            "rule main deletion blocked: absent (read from ruleset and classic)",
            "rule main non-fast-forward blocked: absent (read from ruleset and classic)",
            "rule main pull request required: absent (read from ruleset and classic)",
            "rule main required status checks: absent (read from ruleset and classic)"])

    def test_a_denied_or_missing_answer_is_unmeasured_never_absent(self):
        lines = self.lines("rules_none.json", None)  # 403 or 404 on the protection read
        self.assertEqual(lines[0], "rule main deletion blocked: unmeasured (classic answer not read)")
        self.assertTrue(all("unmeasured" in line for line in lines), lines)
        both = self.lines(None, None)
        self.assertTrue(all("unmeasured (ruleset and classic answer not read)" in line for line in both), both)

    def test_a_rule_one_source_shows_is_present_even_when_the_other_was_not_read(self):
        self.assertEqual(self.lines("rules_all.json", None)[0], "rule main deletion blocked: present (ruleset)")

    def test_malformed_json_is_unmeasured(self):
        lines = self.lines("malformed.json", "malformed.json")
        self.assertTrue(all("unmeasured" in line for line in lines), lines)
        shape = self.lines("rules_malformed_shape.json", "malformed.json")
        self.assertTrue(all("unmeasured" in line for line in shape), shape)

    def test_a_check_without_an_integration_id_says_so(self):
        self.assertEqual(self.lines("rules_check_no_app.json", "protection_check_no_app.json")[3],
                         "rule main required status checks: present: lint (no integration_id; ruleset and classic)")

    def test_no_remote_and_a_foreign_host_are_unmeasured_without_asking_gh(self):
        for key in (self.repo, "example.com/some-owner/reports"):
            lines = self.lines("rules_all.json", "protection_all.json", key=key)
            self.assertEqual(len(lines), 4)
            self.assertTrue(all("unmeasured" in line for line in lines), lines)

    def test_no_line_says_protected(self):
        for answers in (("rules_all.json", "protection_all.json"), ("rules_none.json", "protection_open.json")):
            self.assertFalse(any("protected" in line.lower() for line in self.lines(*answers)))


if __name__ == "__main__":
    unittest.main()
