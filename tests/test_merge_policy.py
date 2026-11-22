"""Tests for merge_policy.py: when a run may merge its own pull request."""
import datetime
import json
import os
import shutil
import stat
import sys
import tempfile

from helpers import RepoCase, run_script, write

FAKE_GH = """#!{python}
import json, os, sys
answers = json.loads(os.environ["FAKE_GH"])
path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "api" else ""
kind = "rules" if "/rules/branches/" in path else "branch"
if answers.get(kind) is None:
    sys.exit(1)
print(json.dumps(answers[kind]))
"""
NO_CHECKS = {"protected": False, "protection": {"enabled": False, "required_status_checks": {
    "enforcement_level": "off", "contexts": [], "checks": []}}}
CLASSIC = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
    "enforcement_level": "non_admins", "contexts": ["script-tests", "engineering-loop/all-pass"], "checks": []}}}
CLASSIC_WITHOUT = {"protection": {"required_status_checks": {
    "enforcement_level": "non_admins", "contexts": ["script-tests", "engineering-loop/verified"], "checks": []}}}
RULESET = [{"type": "pull_request"}, {"type": "required_status_checks", "parameters": {
    "required_status_checks": [{"context": "script-tests"}, {"context": "engineering-loop/all-pass"}],
    "strict_required_status_checks_policy": True}}]
RULESET_WITHOUT = [{"type": "required_status_checks", "parameters": {
    "required_status_checks": [{"context": "script-tests"}]}}]
AUTO = "- Default branch: [main]\n- Merge policy: [auto]\n"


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
        os.symlink(shutil.which("git"), os.path.join(self.bin, "git"))
        self.gh = os.path.join(self.bin, "gh")
        with open(self.gh, "w", encoding="utf-8") as handle:
            handle.write(FAKE_GH.replace("{python}", sys.executable))
        os.chmod(self.gh, os.stat(self.gh).st_mode | stat.S_IXUSR)

    def seen(self, root, hours_ago=0):
        """Write the hook marker as the gate does: a call recorded for a production repo some hours ago."""
        when = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours_ago)
        marker = {"repos": {root: {"seen": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "calls": 1}}}
        return write(self.home, "hook-seen.json", json.dumps(marker) + "\n")

    def policy(self, *args, branch=NO_CHECKS, rules=()):
        """Run merge_policy.py with the stand-in gh answering as given (None: that call fails)."""
        answers = {"branch": branch, "rules": list(rules) if isinstance(rules, tuple) else rules}
        env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
               "PATH": self.bin, "FAKE_GH": json.dumps(answers)}
        code, out, err = run_script("merge_policy.py", "--repo", self.repo, *args, env=env)
        self.assertEqual(code, 0, err)
        return out.strip()

    def test_auto_when_branch_protection_requires_checks(self):
        self.assertEqual(self.policy(branch=CLASSIC), "merge policy: auto")

    def test_auto_when_a_ruleset_requires_checks(self):
        self.assertEqual(self.policy(rules=RULESET), "merge policy: auto")

    def test_pr_only_when_github_requires_no_checks(self):
        self.assertEqual(self.policy(), "merge policy: pr-only (GitHub requires no status checks on main, "
                                        "so engineering-loop/all-pass is not required)")

    def test_pr_only_when_the_required_checks_lack_the_loops_all_pass_status(self):
        missing = "merge policy: pr-only (the required status checks on main do not include engineering-loop/all-pass)"
        self.assertEqual(self.policy(branch=CLASSIC_WITHOUT), missing)
        self.assertEqual(self.policy(rules=RULESET_WITHOUT), missing)
        self.assertEqual(self.policy(branch=CLASSIC_WITHOUT, rules=RULESET_WITHOUT), missing)

    def test_the_all_pass_status_may_come_from_either_the_branch_or_a_ruleset_and_as_a_name_or_an_object(self):
        self.assertEqual(self.policy(branch=CLASSIC_WITHOUT, rules=RULESET), "merge policy: auto")
        objects = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "contexts": [],
                                                              "checks": [{"context": "engineering-loop/all-pass"}]}}}
        self.assertEqual(self.policy(branch=objects), "merge policy: auto")
        lookalike = dict(objects)
        lookalike["protection"] = {"required_status_checks": {"enforcement_level": "everyone", "contexts": [
            "engineering-loop/all-pass-not", "x/engineering-loop/all-pass"]}}
        self.assertIn("do not include engineering-loop/all-pass", self.policy(branch=lookalike))

    def test_protection_that_is_switched_off_or_lists_no_check_does_not_count(self):
        off = {"protection": {"required_status_checks": {"enforcement_level": "off", "contexts": ["x"]}}}
        empty = {"protection": {"required_status_checks": {"enforcement_level": "everyone", "contexts": []}}}
        self.assertIn("pr-only", self.policy(branch=off))
        no_rule = [{"type": "required_status_checks", "parameters": {}}]
        self.assertIn("pr-only", self.policy(branch=empty, rules=no_rule))

    def test_pr_only_when_gh_is_missing(self):
        os.remove(self.gh)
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
        write(self.project, "engineering-loop.md", "- Default branch: main\n- Merge policy: auto   <!-- note -->\n")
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
        with open(self.gh, "w", encoding="utf-8") as handle:
            handle.write(f"#!{sys.executable}\nimport sys\n"
                         f"open({log!r}, 'a').write(sys.argv[2] + '\\n')\nsys.exit(1)\n")
        for name in ("../../..", "a/../b", "-x", "/main", "a//b", "a/./b", "ma\u00efn"):
            write(self.project, "engineering-loop.md", f"- Default branch: [{name}]\n- Merge policy: [auto]\n")
            self.assertEqual(self.policy(branch=CLASSIC), "merge policy: pr-only (the default branch name in the "
                                                          "settings file is not usable)", name)
        self.assertFalse(os.path.exists(log))
        write(self.project, "engineering-loop.md", "- Default branch: [release/1.x]\n- Merge policy: [auto]\n")
        self.policy(branch=CLASSIC)
        with open(log, encoding="utf-8") as handle:
            self.assertEqual(handle.read().split(), ["repos/some-owner/reports/branches/release/1.x",
                                                     "repos/some-owner/reports/rules/branches/release/1.x"])

    def test_R7_an_owner_or_name_that_is_dot_dot_or_odd_in_the_key_is_refused_before_gh_is_asked(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins",
                                        "engineering-loop", "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import merge_policy

        for key in ("github.com/../reports", "github.com/some-owner/..", "github.com/./x", "github.com/some%2fowner/x",
                    "github.com/some owner/x", "github.com/a/b?x=1"):
            enforced, why = merge_policy.github_enforces(key, "main")
            self.assertEqual((enforced, why), (False, "the origin remote's owner or name is not usable, so GitHub "
                                                      "could not be asked"), key)


if __name__ == "__main__":
    import unittest

    unittest.main()
