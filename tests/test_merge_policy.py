"""Tests for merge_policy.py: when a run may merge its own pull request."""
import datetime
import json
import os
import shutil
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, RepoCase, can_symlink, run_script, stand_in, write

sys.path.insert(0, SCRIPTS)
import loop_paths
import merge_policy

FAKE_GH = """#!{python}
import json, os, sys
answers = json.loads(os.environ["FAKE_GH"])
path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "api" else ""
if "/rulesets/" in path:
    answer = answers.get("rulesets", {}).get(path.rsplit("/", 1)[1])
elif "/rules/branches/" in path:
    answer = answers.get("rules")
elif "/branches/" in path:
    answer = answers.get("branch")
else:
    answer = answers.get("repo")
if answer is None:
    sys.exit(1)
print(json.dumps(answer))
"""
NO_CHECKS = {"protected": False, "protection": {"enabled": False, "required_status_checks": {
    "enforcement_level": "off", "contexts": [], "checks": []}}}
APP = 15368
CLASSIC = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
    "enforcement_level": "non_admins", "strict": True, "contexts": ["verify"],
    "checks": [{"context": "verify", "app_id": APP}]}, "enforce_admins": {"enabled": True}}}
RULESET = [{"type": "pull_request", "ruleset_id": 1}, {"type": "required_status_checks", "ruleset_id": 1,
                                                         "parameters": {
    "required_status_checks": [{"context": "verify", "integration_id": APP}],
    "strict_required_status_checks_policy": True}}]
QUEUE = [{"type": "merge_queue", "ruleset_id": 1, "parameters": {}}, {"type": "required_status_checks",
                                                                    "ruleset_id": 1, "parameters": {
    "required_status_checks": [{"context": "verify", "integration_id": APP}],
    "strict_required_status_checks_policy": False}}]
REPO = {"default_branch": "main"}
SOUND = {"1": {"id": 1, "enforcement": "active", "bypass_actors": []}}
VERIFY = "- Verification check: [verify]\n- Verification app: [15368]\n"
PERSON = "merge policy: pr-only (only a person merges into the default branch)"
AUTO = "- Default branch: [main]\n- Merge policy: [auto]\n" + VERIFY


class MergePolicy(RepoCase):
    """A production repo on a loop branch, its specs repo, and a stand-in for the gh command."""

    def setUp(self):
        """Put the repo on GitHub in name, on a loop branch, with settings saying auto and the gate hook seen."""
        super().setUp()
        self.git("remote", "add", "origin", "https://github.com/some-owner/reports.git")
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, _ = self.specs_repo()
        self.project = os.path.join(self.specs, "reports")
        self.settings = write(self.project, "engineering-loop.md", AUTO)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.marker = self.seen(self.repo)
        bin_dir = tempfile.TemporaryDirectory()
        self.addCleanup(bin_dir.cleanup)
        self.bin = bin_dir.name
        git = shutil.which("git")
        self.git_stand_in = os.path.join(self.bin, os.path.basename(git))
        if can_symlink():
            os.symlink(git, self.git_stand_in)
        else:
            shutil.copy(git, self.git_stand_in)
        self.gh = stand_in(self.bin, "gh", FAKE_GH)

    def seen(self, root, hours_ago=0):
        """Write the hook marker as the gate does: a call recorded for a production repo some hours ago."""
        when = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours_ago)
        marker = {"repos": {root: {"seen": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "calls": 1}}}
        return write(self.home, "hook-seen.json", json.dumps(marker) + "\n")

    def policy(self, *args, branch=NO_CHECKS, rules=(), repo=REPO, rulesets=SOUND):
        """Run merge_policy.py with the stand-in gh answering as given (None: that call fails)."""
        answers = {"branch": branch, "rules": list(rules) if isinstance(rules, tuple) else rules, "repo": repo,
                   "rulesets": rulesets}
        env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
               "PATH": self.bin, "FAKE_GH": json.dumps(answers)}
        code, out, err = run_script("merge_policy.py", "--repo", self.repo, *args, env=env)
        self.assertEqual(code, 0, err)
        return out.strip()

    def test_another_settings_file_cannot_be_named(self):
        write(self.project, "engineering-loop.md", "- Default branch: [main]\n- Merge policy: [pr-only]\n")
        elsewhere = write(self.specs, "elsewhere.md", AUTO)
        env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        code, out, _ = run_script("merge_policy.py", "--repo", self.repo, "--settings", elsewhere, env=env)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(self.policy(branch=CLASSIC), PERSON)

    def test_the_default_branch_is_pr_only_whatever_the_settings_and_github_say(self):
        for answers in ({"branch": CLASSIC}, {"rules": RULESET}, {"rules": QUEUE}, {"branch": None, "rules": None}):
            self.assertEqual(self.policy(**answers), PERSON, answers)
        self.assertEqual(self.policy("--pr-only", branch=CLASSIC), PERSON)
        self.git("checkout", "-q", "main")
        self.assertEqual(self.policy(branch=CLASSIC), PERSON)

    def test_outside_a_repository_is_an_error(self):
        code, _, err = run_script("merge_policy.py", "--repo", os.path.dirname(self.bin))
        self.assertEqual(code, 2)
        self.assertIn("not inside a git repository", err)

    def test_F7_a_default_branch_name_that_would_leave_the_api_path_is_not_used_and_gh_is_never_asked(self):
        log = os.path.join(self.home, "gh.log")
        stand_in(self.bin, "gh", f"#!{{python}}\nimport sys\n"
                 f"open({log!r}, 'a').write(sys.argv[2] + '\\n')\nsys.exit(1)\n")
        for name in ("../../..", "a/../b", "-x", "/main", "a//b", "a/./b", "ma\u00efn"):
            write(self.project, "engineering-loop.md", f"- Default branch: [{name}]\n- Merge policy: [auto]\n" + VERIFY)
            self.assertEqual(self.policy(branch=CLASSIC), PERSON, name)
        write(self.project, "engineering-loop.md", "- Default branch: [release/1.x]\n- Merge policy: [auto]\n" + VERIFY)
        self.assertEqual(self.policy(branch=CLASSIC), PERSON)
        self.assertFalse(os.path.exists(log))


    def reason(self, key, branch="project/demo"):
        """B1 (no gh, no remote): return what requires_checks says about a branch, gh found only in self.bin."""
        with mock.patch.dict(os.environ, {"PATH": self.bin}):
            return merge_policy.requires_checks(key, branch)

    def test_a_repo_with_no_origin_is_pr_only_and_the_reason_says_no_remote(self):
        self.git("remote", "remove", "origin")
        key = loop_paths.project_key(self.repo)
        self.assertEqual(key, self.repo)
        enforced, why = self.reason(key)
        self.assertFalse(enforced)
        self.assertIn("no remote", why)
        self.assertEqual(self.policy(branch=CLASSIC), PERSON)

    def test_no_gh_on_path_is_pr_only_and_the_reason_says_no_gh(self):
        os.remove(self.gh)
        enforced, why = self.reason("github.com/some-owner/reports")
        self.assertFalse(enforced)
        self.assertIn("no gh", why)

    def test_the_reason_reaches_the_decision_for_an_item_that_asked_for_auto(self):
        os.remove(self.gh)
        with mock.patch.object(merge_policy, "approved_preflight", return_value=("- Item merges: auto\n", None)), \
                mock.patch.object(merge_policy, "on_loop_branch", return_value=True), \
                mock.patch.object(merge_policy.loop_gate, "hooks_installed", return_value=True), \
                mock.patch.object(merge_policy, "hook_recorded", return_value=True), \
                mock.patch.object(merge_policy.loop_paths, "layout_of", return_value=1), \
                mock.patch.dict(os.environ, {"PATH": self.bin}):
            for key, word in (("github.com/some-owner/reports", "no gh"), (self.repo, "no remote")):
                with self.subTest(key=key):
                    paths = {"folder": self.project, "production": self.repo, "key": key}
                    policy, why = merge_policy.decide_item(self.repo, paths, {"base": "project/demo"}, [])
                    self.assertEqual(policy, "pr-only")
                    self.assertIn(word, why)

    def test_with_gh_present_nothing_is_relaxed(self):
        env = {"FAKE_GH": json.dumps({"branch": CLASSIC, "rules": [], "repo": REPO, "rulesets": SOUND}), "PATH": self.bin}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(merge_policy.requires_checks("github.com/some-owner/reports", "project/demo"), (True, None))
        env["FAKE_GH"] = json.dumps({"branch": NO_CHECKS, "rules": [], "repo": REPO, "rulesets": SOUND})
        with mock.patch.dict(os.environ, env):
            enforced, why = merge_policy.requires_checks("github.com/some-owner/reports", "project/demo")
        self.assertEqual(enforced, False)
        self.assertNotIn("no gh", why)
        self.assertNotIn("no remote", why)
        env["FAKE_GH"] = json.dumps({"branch": None, "rules": None})
        with mock.patch.dict(os.environ, env):
            self.assertEqual(merge_policy.requires_checks("github.com/some-owner/reports", "project/demo"),
                             (False, "GitHub could not be asked about the required checks on project/demo"))
        self.assertEqual(self.policy(branch=CLASSIC), PERSON)


if __name__ == "__main__":
    import unittest

    unittest.main()
