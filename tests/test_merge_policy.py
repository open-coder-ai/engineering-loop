"""Tests for merge_policy.py: when a run may merge its own pull request."""
import datetime
import json
import os
import shutil
import sys
import tempfile

from helpers import RepoCase, can_symlink, run_script, stand_in, write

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
UNRELATED = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
    "enforcement_level": "non_admins", "strict": True, "contexts": ["script-tests"], "checks": []}}}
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

    def test_auto_when_branch_protection_requires_the_named_check_up_to_date(self):
        self.assertEqual(self.policy(branch=CLASSIC), "merge policy: auto")

    def test_auto_when_a_ruleset_requires_the_named_check_up_to_date(self):
        self.assertEqual(self.policy(rules=RULESET), "merge policy: auto")

    def test_auto_when_a_merge_queue_rule_is_required(self):
        self.assertEqual(self.policy(rules=QUEUE), "merge policy: auto")

    def test_only_an_unrelated_required_check_is_pr_only(self):
        self.assertIn("does not require any of the named verification checks", self.policy(branch=UNRELATED))

    def test_no_verification_check_named_is_pr_only_with_the_reason(self):
        write(self.project, "engineering-loop.md", "- Default branch: [main]\n- Merge policy: [auto]\n")
        self.assertEqual(self.policy(branch=UNRELATED), "merge policy: pr-only (no verification check is named in "
                         "the settings; the loop's own GitHub check is parked, so the run stops at the pull request)")

    def test_named_check_that_is_not_required_is_pr_only(self):
        self.assertIn("pr-only (GitHub does not require", self.policy(branch=NO_CHECKS))

    def test_required_check_from_another_app_is_pr_only(self):
        other = [{"type": "required_status_checks", "ruleset_id": 1, "parameters": {
            "required_status_checks": [{"context": "verify", "integration_id": 7}],
            "strict_required_status_checks_policy": True}}]
        self.assertIn("does not come from the app 15368", self.policy(rules=other))

    def test_no_verification_app_named_is_pr_only_whatever_github_reports(self):
        write(self.project, "engineering-loop.md", "- Default branch: [main]\n- Merge policy: [auto]\n"
                                                    "- Verification check: [verify]\n")
        reason = "pr-only (no verification app is named in the settings; name the app that produces the check)"
        for answers in ({"rules": RULESET}, {"branch": CLASSIC}, {"rules": [{"type": "required_status_checks",
                        "ruleset_id": 1, "parameters": {"required_status_checks": [{"context": "verify"}],
                                                        "strict_required_status_checks_policy": True}}]}):
            self.assertEqual(self.policy(**answers), "merge policy: " + reason)

    def test_matching_check_that_is_neither_up_to_date_nor_queued_is_pr_only(self):
        loose = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "strict": False,
                                                           "checks": [{"context": "verify", "app_id": APP}]}}}
        self.assertIn("requires no up-to-date rule or merge queue", self.policy(branch=loose))
        ruleset = [{"type": "required_status_checks", "ruleset_id": 1, "parameters": {
            "required_status_checks": [{"context": "verify", "integration_id": APP}]}}]
        self.assertIn("requires no up-to-date rule or merge queue", self.policy(rules=ruleset))

    def test_strict_and_queue_are_bound_to_the_rule_that_requires_the_named_check(self):
        other_strict = {"type": "required_status_checks", "ruleset_id": 2, "parameters": {
            "required_status_checks": [{"context": "script-tests", "integration_id": APP}],
            "strict_required_status_checks_policy": True}}
        loose_named = {"type": "required_status_checks", "ruleset_id": 1, "parameters": {
            "required_status_checks": [{"context": "verify", "integration_id": APP}],
            "strict_required_status_checks_policy": False}}
        for rules in ([loose_named, other_strict], [loose_named, {"type": "merge_queue", "ruleset_id": 2}]):
            self.assertIn("requires no up-to-date rule or merge queue", self.policy(rules=rules), rules)
        self.assertEqual(self.policy(rules=[loose_named, {"type": "merge_queue", "ruleset_id": 1}]),
                         "merge policy: auto")
        loose = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "strict": False,
                                                           "checks": [{"context": "verify", "app_id": APP}]},
                                "enforce_admins": {"enabled": True}}}
        self.assertIn("requires no up-to-date rule or merge queue", self.policy(branch=loose, rules=[other_strict]))

    def test_a_ruleset_that_is_not_active_or_has_bypass_actors_or_cannot_be_read_is_pr_only(self):
        cases = (({"1": {"enforcement": "evaluate", "bypass_actors": []}}, "ruleset 1 is not active"),
                 ({"1": {"enforcement": "disabled", "bypass_actors": []}}, "ruleset 1 is not active"),
                 ({"1": {"enforcement": "active", "bypass_actors": [{"actor_id": 5}]}}, "has bypass actors"),
                 ({"1": {"enforcement": "active"}}, "has bypass actors or does not report them"),
                 ({}, "ruleset 1 could not be read"))
        for rulesets, says in cases:
            self.assertIn(says, self.policy(rules=RULESET, rulesets=rulesets))
            self.assertIn(says, self.policy(rules=QUEUE, rulesets=rulesets))

    def test_classic_protection_that_does_not_bind_administrators_is_pr_only(self):
        for admins in ({"enabled": False}, None, True):
            answer = json.loads(json.dumps(CLASSIC))
            answer["protection"].pop("enforce_admins")
            if admins is not None:
                answer["protection"]["enforce_admins"] = admins
            self.assertIn("does not apply to administrators", self.policy(branch=answer), admins)

    def test_the_settings_default_branch_must_be_the_repositorys_own(self):
        self.assertEqual(self.policy(branch=CLASSIC, repo={"default_branch": "trunk"}), "merge policy: pr-only (the "
                         "settings name main as the default branch; the repository's is trunk)")
        for repo in (None, {}, {"default_branch": 3}, ["main"]):
            self.assertIn("pr-only (GitHub could not be asked for the repository's default branch",
                          self.policy(branch=CLASSIC, repo=repo), repo)

    def test_every_named_check_must_be_required_and_from_the_named_app(self):
        write(self.project, "engineering-loop.md", AUTO.replace("[verify]", "[verify, lint]"))
        self.assertIn("does not require the named verification check lint", self.policy(branch=CLASSIC))
        both = json.loads(json.dumps(CLASSIC))
        both["protection"]["required_status_checks"]["checks"].append({"context": "lint", "app_id": APP})
        self.assertEqual(self.policy(branch=both), "merge policy: auto")
        both["protection"]["required_status_checks"]["checks"][1]["app_id"] = 7
        self.assertIn("does not come from the app 15368", self.policy(branch=both))

    def test_the_hook_marker_and_an_auto_line_alone_are_not_enough(self):
        self.assertIn("pr-only", self.policy())

    def test_pr_only_when_github_requires_no_checks(self):
        self.assertEqual(self.policy(), "merge policy: pr-only (GitHub does not require any of the named "
                                        "verification checks on main)")

    def test_protection_that_is_switched_off_or_lists_no_check_does_not_count(self):
        off = {"protection": {"required_status_checks": {"enforcement_level": "off", "contexts": ["x"]}}}
        empty = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "contexts": []}}}
        self.assertIn("pr-only", self.policy(branch=off))
        no_rule = [{"type": "required_status_checks", "parameters": {}}]
        self.assertIn("pr-only", self.policy(branch=empty, rules=no_rule))

    def test_pr_only_when_gh_is_missing(self):
        for leftover in (self.gh, self.gh + ".cmd"):
            if os.path.exists(leftover):
                os.remove(leftover)
        self.assertIn("pr-only (the gh command is not installed", self.policy(branch=CLASSIC))

    def test_pr_only_when_gh_fails(self):
        self.assertIn("pr-only (GitHub could not be asked", self.policy(branch=None, rules=None))
        self.assertIn("pr-only (GitHub could not be asked", self.policy(branch=NO_CHECKS, rules=None))

    def test_pr_only_when_the_remote_is_not_github(self):
        self.git("remote", "set-url", "origin", "https://gitlab.com/some-owner/reports.git")
        self.assertIn("pr-only (the origin remote is not a github.com repository", self.policy(branch=CLASSIC))

    def test_pr_only_when_the_settings_file_is_missing(self):
        os.remove(self.settings)
        self.assertIn("pr-only (the settings file", self.policy(branch=CLASSIC))

    def test_pr_only_when_the_settings_say_so_or_are_left_as_the_template(self):
        for line in ("- Merge policy: [pr-only]", "- Merge policy: [auto | pr-only]", "- Merge policy: automatic"):
            write(self.project, "engineering-loop.md", f"- Default branch: [main]\n{line}\n")
            self.assertEqual(self.policy(branch=CLASSIC),
                             "merge policy: pr-only (the settings file does not say 'Merge policy: auto')", line)

    def test_auto_is_read_with_a_trailing_comment(self):
        write(self.project, "engineering-loop.md", "- Default branch: main\n- Merge policy: auto   <!-- note -->\n"
              + VERIFY)
        self.assertEqual(self.policy(branch=CLASSIC), "merge policy: auto")

    def test_pr_only_when_the_gate_has_recorded_no_hook_call(self):
        os.remove(self.marker)
        self.assertIn("pr-only (the loop's gate has recorded no hook call for this repo", self.policy(branch=CLASSIC))

    def test_a_marker_in_the_spec_folder_does_not_count(self):
        os.remove(self.marker)
        write(self.project, "001-export/.run/gate-hook.json", '{"seen": "now", "calls": 1}\n')
        self.assertIn("recorded no hook call", self.policy(branch=CLASSIC))

    def test_a_hook_call_for_another_repo_or_more_than_twelve_hours_old_does_not_count(self):
        self.seen(os.path.dirname(self.repo))
        self.assertIn("recorded no hook call", self.policy(branch=CLASSIC))
        self.seen(self.repo, hours_ago=13)
        self.assertIn("recorded no hook call", self.policy(branch=CLASSIC))
        self.seen(self.repo, hours_ago=11)
        self.assertEqual(self.policy(branch=CLASSIC), "merge policy: auto")

    def test_a_marker_that_is_not_what_the_gate_writes_does_not_count(self):
        for text in ("", "{}", '{"repos": "yes"}', '{"repos": {"%s": {"seen": "now"}}}' % self.repo):
            write(self.home, "hook-seen.json", text)
            self.assertIn("recorded no hook call", self.policy(branch=CLASSIC), text)

    def test_pr_only_off_a_loop_branch(self):
        self.git("checkout", "-q", "main")
        self.assertIn("pr-only (the production repo is not on a loop branch", self.policy(branch=CLASSIC))

    def test_an_answer_that_is_not_the_shape_expected_is_could_not_be_asked(self):
        for branch in ({"protection": "yes"}, {"protection": {"required_status_checks": "all"}}, ["x"], "text",
                       {"protection": {"required_status_checks": {"enforcement_level": "everyone", "contexts": "x"}}}):
            self.assertIn("pr-only (GitHub could not be asked", self.policy(branch=branch), branch)
        for rules in ({"type": "required_status_checks"}, ["text"],
                      [{"type": "required_status_checks", "parameters": "all"}],
                      [{"type": "required_status_checks", "parameters": {"required_status_checks": "all"}}]):
            self.assertIn("pr-only (GitHub could not be asked", self.policy(rules=rules), rules)

    def test_the_flag_overrides_auto(self):
        self.assertEqual(self.policy("--pr-only", branch=CLASSIC), "merge policy: pr-only (asked for with --pr-only)")

    def test_another_settings_file_cannot_be_named(self):
        write(self.project, "engineering-loop.md", "- Default branch: [main]\n- Merge policy: [pr-only]\n")
        elsewhere = write(self.specs, "elsewhere.md", AUTO)
        env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        code, out, _ = run_script("merge_policy.py", "--repo", self.repo, "--settings", elsewhere, env=env)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("pr-only (the settings file does not say", self.policy(branch=CLASSIC))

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
            self.assertEqual(self.policy(branch=CLASSIC), "merge policy: pr-only (the default branch name in the "
                                                          "settings file is not usable)", name)
        self.assertFalse(os.path.exists(log))
        write(self.project, "engineering-loop.md", "- Default branch: [release/1.x]\n- Merge policy: [auto]\n" + VERIFY)
        self.policy(branch=CLASSIC)
        with open(log, encoding="utf-8") as handle:
            self.assertEqual(handle.read().split(), [
                "repos/some-owner/reports", "repos/some-owner/reports/branches/release/1.x",
                "repos/some-owner/reports/rules/branches/release/1.x"])

    def test_R7_an_owner_or_name_that_is_dot_dot_or_odd_in_the_key_is_refused_before_gh_is_asked(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins",
                                        "engineering-loop", "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import merge_policy

        for key in ("github.com/../reports", "github.com/some-owner/..", "github.com/./x", "github.com/some%2fowner/x",
                    "github.com/some owner/x", "github.com/a/b?x=1"):
            enforced, why = merge_policy.github_enforces(key, "main", {"verify"}, "")
            self.assertEqual((enforced, why), (False, "the origin remote's owner or name is not usable, so GitHub "
                                                      "could not be asked"), key)


if __name__ == "__main__":
    import unittest

    unittest.main()
