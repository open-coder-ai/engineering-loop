"""preflight.token_rights: whether the token preflight runs with can bypass the branch rules, from recorded answers."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, stand_in

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
KEY = "github.com/some-owner/reports"
FAKE_GH = """#!{python}
import json, os, sys
answers = json.loads(os.environ["FAKE_GH"])
path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "api" else ""
kind = "rules" if "/rules/branches/" in path else "ruleset" if "/rulesets/" in path else "repo"
name = answers.get(kind)
if name is None:
    sys.stderr.write("gh: HTTP 403\\n")
    sys.exit(1)
folder = "branch_rules" if kind == "rules" else "token_rights"
sys.stdout.write(open(os.path.join(os.environ["FAKE_DATA"], folder, name), encoding="utf-8").read())
"""
RULES = "rules_all.json"
GOT = {"rules": RULES, "ruleset": "ruleset_no_bypass.json"}


class TokenRights(RepoCase):
    """One line on the token: admin or not, and whether a ruleset's bypass actors cover it; never a verdict."""

    def setUp(self):
        """Put a stand-in gh, which serves recorded answers, in a folder of its own."""
        super().setUp()
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.gh = stand_in(tools.name, "gh", FAKE_GH)

    def lines(self, repo, key=KEY, **more):
        """Return token_rights' lines when gh serves these data files (None: gh answers 403)."""
        env = {"FAKE_GH": json.dumps({"repo": repo, **more}), "FAKE_DATA": DATA}
        with mock.patch.dict(os.environ, env), mock.patch.object(preflight.loop_paths, "project_key",
                                                                 return_value=key):
            return preflight.token_rights({"root": self.repo, "gh": [self.gh], "pre": "- Default branch: main\n"})

    def test_an_admin_token_warns_and_says_why_it_matters(self):
        [line] = self.lines("repo_admin.json", **GOT)
        self.assertTrue(line.startswith("WARN token: admin on some-owner/reports"), line)
        self.assertIn("an admin token can merge past the rules, so the rules alone do not stop the loop's token", line)

    def test_a_token_that_is_not_admin_is_plain_information(self):
        [line] = self.lines("repo_not_admin.json", **GOT)
        self.assertTrue(line.startswith("token: not admin on some-owner/reports"), line)
        self.assertNotIn("WARN", line)

    def test_missing_permissions_is_unmeasured_never_inferred(self):
        [line] = self.lines("repo_no_permissions.json", **GOT)
        self.assertTrue(line.startswith("token: unmeasured"), line)
        self.assertNotIn("WARN", line)

    def test_a_denied_or_missing_repo_answer_is_unmeasured(self):  # gh fails the same way for a 403 and a 404
        [line] = self.lines(None, **GOT)
        self.assertTrue(line.startswith("token: unmeasured"), line)
        self.assertNotIn("WARN", line)

    def test_a_permissions_that_is_not_an_object_is_unmeasured_not_a_crash(self):
        for repo in ("repo_permissions_null.json", "repo_permissions_list.json"):
            [line] = self.lines(repo, **GOT)
            self.assertTrue(line.startswith("token: unmeasured"), line)

    def test_a_ruleset_answer_that_is_not_an_object_is_unmeasured_not_a_crash(self):
        for ruleset in ("ruleset_list.json", "ruleset_string.json"):
            [line] = self.lines("repo_not_admin.json", rules=RULES, ruleset=ruleset)
            self.assertIn("ruleset 1 bypass: unmeasured (bypass actors not readable)", line)

    def test_an_admin_role_bypass_covers_the_token(self):
        [line] = self.lines("repo_admin.json", rules=RULES, ruleset="ruleset_bypass_admin_role.json")
        self.assertIn("ruleset 1 bypass: repository role admin covers the token", line)

    def test_an_admin_role_bypass_does_not_cover_a_token_that_is_not_admin(self):
        [line] = self.lines("repo_not_admin.json", rules=RULES, ruleset="ruleset_bypass_admin_role.json")
        self.assertNotIn("covers the token", line)
        self.assertNotIn("WARN", line)

    def test_an_app_or_team_bypass_is_listed_and_whether_it_is_the_token_is_unmeasured(self):
        [line] = self.lines("repo_not_admin.json", rules=RULES, ruleset="ruleset_bypass_app_team.json")
        self.assertIn("ruleset 1 bypass: 1 app and 1 team listed; whether the token is one is unmeasured", line)

    def test_bypass_actors_that_cannot_be_read_are_unmeasured(self):
        for ruleset in ("ruleset_bypass_hidden.json", None):  # the field is absent for a non-admin; or gh fails
            [line] = self.lines("repo_not_admin.json", rules=RULES, ruleset=ruleset)
            self.assertIn("ruleset 1 bypass: unmeasured (bypass actors not readable)", line)

    def test_no_rules_read_leaves_the_bypass_unmeasured(self):
        [line] = self.lines("repo_not_admin.json", rules=None)
        self.assertIn("bypass: unmeasured (no ruleset answer read)", line)

    def test_no_remote_and_a_foreign_host_are_unmeasured_without_asking_gh(self):
        for key in (self.repo, "example.com/some-owner/reports"):
            [line] = self.lines("repo_admin.json", key=key, **GOT)
            self.assertTrue(line.startswith("token: unmeasured"), line)

    def test_no_line_says_protected_or_safe(self):
        for repo in ("repo_admin.json", "repo_not_admin.json", None):
            [line] = self.lines(repo, **GOT)
            self.assertFalse(any(word in line.lower() for word in ("protected", "safe")), line)


if __name__ == "__main__":
    unittest.main()
