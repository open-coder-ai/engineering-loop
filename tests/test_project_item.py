"""Tests for project mode's base branch: item.json, the gate's base and rule 6, and the merge policy for an item."""
import datetime
import hashlib
import json
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, stand_in, seal, write, allow_remote
from test_loop_gate import SPEC, VERIFY
from test_merge_policy import FAKE_GH as POLICY_GH

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402

BASE = "project/demo"
NO_PR = "in project mode an item opens no pull request"
STEP = "project_step.py run"
RULES = "\n## Project rules\n| Rule | Its test | The runner's line |\n| --- | --- | --- |\n" \
        "| P1 | tests/test_export.py | 1 passed |\n"
FAKE_GH = """#!{python}
import os, sys
args = sys.argv[1:]
if args[:2] == ["pr", "view"] and "--json" in args:
    names = {"headRefName": "FAKE_GH_HEAD", "baseRefName": "FAKE_GH_BASE"}
    value = os.environ.get(names.get(args[args.index("--json") + 1], ""))
    if value is None:
        sys.exit(1)
    print(value)
    sys.exit(0)
sys.exit(1)
"""
PREFLIGHT = "# Preflight\n- Item merges: auto\n"
SETTINGS = "- Default branch: [main]\n"


def approval_of(preflight, listed=True):
    """Return an approval.json text that lists the hash of a preflight.md text, or lists no preflight.md."""
    files = {}
    if listed:
        files["preflight.md"] = hashlib.sha256(preflight.encode()).hexdigest()
    return json.dumps({"approved_by": "a person", "files": files}) + "\n"


APPROVAL = approval_of(PREFLIGHT)
CHECKED = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
    "enforcement_level": "non_admins", "contexts": ["ci"], "checks": []}}}
UNCHECKED = {"protected": False, "protection": {"enabled": False, "required_status_checks": {
    "enforcement_level": "off", "contexts": [], "checks": []}}}


class ItemRepo(RepoCase):
    """A production repo with a bare origin, a project branch on it, a specs repo and a stand-in gh."""

    def setUp(self):
        """Push main and a project branch to a bare origin, set the specs repo, and approve a project."""
        super().setUp()
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.bare = os.path.join(remote.name, "demo.git")
        os.mkdir(self.bare)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.bare)
        self.git("remote", "add", "origin", self.bare)
        self.git("push", "-q", "-u", "origin", "main")
        self.git("checkout", "-q", "-b", BASE)
        write(self.repo, "PROJECT.md", "the project branch\n")
        self.project_tip = self.commit("project start")
        self.git("push", "-q", "origin", BASE)
        self.git("checkout", "-q", "main")
        self.specs, self.folder = self.specs_repo()
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
            self.git("config", key, value, repo=self.specs)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        allow_remote(self.bare, self.home)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        self.approval = write(self.folder, "project/approval.json", APPROVAL)
        write(self.folder, "project/preflight.md", PREFLIGHT)
        write(self.folder, "engineering-loop.md", SETTINGS)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "settings and approval", repo=self.specs)
        bin_dir = tempfile.TemporaryDirectory()
        self.addCleanup(bin_dir.cleanup)
        self.bin = bin_dir.name
        stand_in(self.bin, "gh", FAKE_GH)
        self.env["PATH"] = self.bin + os.pathsep + os.environ["PATH"]

    def paths(self, *args):
        """Run loop_paths.py for the production repo; return (exit code, printed lines as a dict, error text)."""
        code, out, err = run_script("loop_paths.py", *args, "--repo", self.repo, env=self.env)
        return code, dict(line.split(": ", 1) for line in out.splitlines()), err

    def link(self):
        """Save the specs repo for the production repo, under the folder name the settings already sit in."""
        return self.paths("set", "--specs", self.specs, "--name", os.path.basename(self.folder))

    def reserve(self, slug, *extra):
        """Reserve a spec number, with the item flags unless extra says otherwise."""
        return self.paths("reserve", "--slug", slug, *extra)

    def gate(self, event, *extra):
        """Run the gate's check for an event."""
        return run_script("loop_gate.py", "check", event, "--repo", self.repo, *extra, env=self.env)

    def hook(self, command, **env):
        """Send a pre-tool hook event for a shell command; return the parsed answer, or None when silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, **env}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def item(self, slug="export", item="W001", base=BASE, fetch=True):
        """Reserve an item and cut its branch from the (fetched) tip of its base; return its spec folder."""
        code, shown, err = self.reserve(slug, "--item", item, "--base", base)
        self.assertEqual(code, 0, err)
        if fetch:
            self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], f"origin/{base}" if fetch else base)
        self.number = shown["spec number"]
        return shown["spec folder"]

    def build(self, folder, name):
        """Write the spec and plan, a tests commit and a code commit, then verify, push and record, as a run does."""
        write(folder, "spec.md", SPEC)
        write(folder, "plan.md", "# Plan\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "spec and plan", repo=self.specs)
        write(self.repo, "tests/test_export.py", f"assert True  # {name}\n")
        self.commit(f"[{self.number}] T01 tests: {name}")
        write(self.repo, "src/export.py", f"def export(): return '{name}'\n")
        self.commit(f"[{self.number}] T01: {name}")
        code, stamp, err = run_script("verify_record.py", "stamp", folder, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        write(folder, "verify.md", VERIFY.replace("__STAMP__", stamp.strip()) + RULES)
        seal(folder)
        self.git("push", "-q", "-u", "origin", "HEAD")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "verify", repo=self.specs)

    def land(self, branch, into=BASE):
        """Do what GitHub does on a merge: put the item branch on the target branch of the bare origin."""
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "--detach", f"origin/{into}")
        self.git("merge", "-q", "--no-ff", "-m", f"merge {branch}", branch)
        self.git("push", "-q", "origin", f"HEAD:refs/heads/{into}")
        self.git("checkout", "-q", "main")


class ReserveItem(ItemRepo):
    """loop_paths.py reserve --item --base: item.json beside the claim file."""

    def setUp(self):
        """Save the specs repo for the production repo."""
        super().setUp()
        self.assertEqual(self.link()[0], 0)

    def read(self, folder):
        """Return the parsed item.json of a spec folder."""
        with open(os.path.join(folder, "item.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_an_item_reservation_writes_item_json_and_commits_it_with_the_claim(self):
        code, shown, err = self.reserve("export", "--item", "W012", "--base", BASE)
        self.assertEqual(code, 0, err)
        sha = hashlib.sha256(APPROVAL.encode()).hexdigest()
        self.assertEqual(self.read(shown["spec folder"]), {"item": "W012", "base": BASE, "approval": sha})
        self.assertEqual((shown["item"], shown["base"], shown["branch"]), ("W012", BASE, "loop/001-export"))
        name = os.path.basename(self.folder)
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD", repo=self.specs).splitlines(),
                         [".gitignore", f"{name}/.production-key", f"{name}/001-export/claim",
                          f"{name}/001-export/item.json"])
        self.assertEqual(self.git("status", "--porcelain", "--", f"{name}/001-export", repo=self.specs), "")

    def test_an_approval_hash_can_be_given_and_is_checked(self):
        sha = "ab" * 32
        code, shown, err = self.reserve("export", "--item", "W001", "--base", BASE, "--approval", sha)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(shown["spec folder"])["approval"], sha)
        code, _, err = self.reserve("other", "--item", "W002", "--base", BASE, "--approval", "abc")
        self.assertEqual(code, 2)
        self.assertIn("no approval to record", err)

    def test_a_repair_item_id_is_accepted_and_no_other_letter_is(self):
        code, shown, err = self.reserve("repair", "--item", "R001", "--base", BASE)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(shown["spec folder"])["item"], "R001")
        self.assertEqual(loop_paths.parse_item(json.dumps({"item": "R012", "base": BASE, "approval": "a" * 64}),
                                               "x")["item"], "R012")
        for wrong in ("X001", "RW1", "R", "r001", "R00a"):
            self.assertEqual(self.reserve("other", "--item", wrong, "--base", BASE)[0], 2, wrong)
            with self.assertRaises(loop_paths.NotSet, msg=wrong):
                loop_paths.parse_item(json.dumps({"item": wrong, "base": BASE, "approval": "a" * 64}), "x")

    def test_a_reservation_without_item_writes_no_item_json_and_prints_no_item_lines(self):
        code, shown, err = self.reserve("export")
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(os.path.join(shown["spec folder"], "item.json")))
        self.assertEqual(sorted(shown), ["branch", "spec folder", "spec number"])

    def test_every_wrong_item_reservation_is_refused_and_leaves_no_folder(self):
        wrong = (
            (("--item", "W001"), "go together"),
            (("--base", BASE), "go together"),
            (("--item", "W001", "--base", "main"), "never targets the default branch"),
            (("--item", "W001", "--base", "feature/x"), "project branch"),
            (("--item", "W001", "--base", "project/"), "project branch"),
            (("--item", "item1", "--base", BASE), "item ID"),
        )
        for flags, reason in wrong:
            code, _, err = self.reserve("export", *flags)
            self.assertEqual(code, 2, flags)
            self.assertIn(reason, err, flags)
        os.remove(self.approval)
        code, _, err = self.reserve("export", "--item", "W001", "--base", BASE)
        self.assertEqual(code, 2)
        self.assertIn("no approval to record", err)
        self.assertEqual([name for name in os.listdir(self.folder) if name[:1].isdigit()], [])

    def test_a_renumbered_reservation_keeps_its_item_json(self):
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.git("init", "-q", "--bare", "-b", "main", repo=remote.name)
        allow_remote(remote.name, self.home)
        self.git("remote", "add", "origin", remote.name, repo=self.specs)
        self.git("push", "-q", "-u", "origin", "main", repo=self.specs)
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.git("clone", "-q", remote.name, other.name, repo=self.specs)
        clone = os.path.realpath(other.name)
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com")):
            self.git("config", key, value, repo=clone)
        name = os.path.basename(self.folder)
        write(clone, f"{name}/001-theirs/claim", "Reserved: someone else\n")
        self.git("add", "-A", repo=clone)
        self.git("commit", "-q", "-m", "theirs", repo=clone)
        self.git("push", "-q", "origin", "HEAD:main", repo=clone)
        code, shown, err = self.reserve("export", "--item", "W003", "--base", BASE)
        self.assertEqual(code, 0, err)
        self.assertEqual(shown["spec number"], "002")
        self.assertEqual(self.read(shown["spec folder"])["item"], "W003")
        self.assertIn(f"{name}/002-export/item.json", self.git("ls-tree", "-r", "--name-only", "main",
                                                               repo=remote.name).splitlines())


class ItemGate(ItemRepo):
    """The gate in project mode: the base is the project branch, and rule 6 holds an item to it."""

    def setUp(self):
        """Reserve an item, build it on its branch and verify it."""
        super().setUp()
        self.link()
        self.spec = self.item()
        self.build(self.spec, "export")

    def test_a_verified_item_passes_with_its_project_branch_as_the_base(self):
        for event in ("commit", "push"):
            self.assertEqual(self.gate(event)[0], 0, event)
        for event in ("pr", "merge"):
            code, out, err = self.gate(event, "--base", BASE)
            self.assertEqual(code, 0, out + err)

    def test_a_pull_request_into_the_default_branch_is_refused_at_the_check_and_the_hook(self):
        for event in ("pr", "merge"):
            code, out, _ = self.gate(event, "--base", "main")
            self.assertEqual(code, 1, event)
            self.assertIn("An item merges only into the project branch project/demo", out)
            self.assertIn("never into the default branch", out)
        for command in ("gh pr create --base main --fill", "gh pr create --base=main --fill",
                        "gh pr create -B main --fill", "gh pr create --fill --base other"):
            self.assertIn("item base:", self.hook(command)["permissionDecisionReason"], command)

    def test_a_pull_request_that_names_no_base_is_refused_because_gh_would_choose_the_default_branch(self):
        for event in ("pr", "merge"):
            code, out, _ = self.gate(event)
            self.assertEqual(code, 1, event)
            self.assertIn("does not say its base branch", out)
        self.assertIn("does not say its base branch", self.hook("gh pr create --fill")["permissionDecisionReason"])

    def test_the_hook_refuses_an_items_pull_request_into_the_project_branch_too(self):
        # Rule 6 since the project branch rule is wired in: an item opens no pull request, the step merges it.
        for command in (f"gh pr create --base {BASE} --fill", f"gh pr create --base={BASE} --fill",
                        f"gh pr create -B {BASE} --title t --body b"):
            self.assertIn(NO_PR, self.hook(command)["permissionDecisionReason"], command)

    def test_a_merge_is_judged_by_the_base_gh_reports_for_the_pull_request(self):
        head = {"FAKE_GH_HEAD": f"loop/{self.number}-export"}
        for command in ("gh pr merge 12 --squash", "gh api -X PUT repos/o/r/pulls/12/merge"):  # only the step merges
            self.assertIn(STEP, self.hook(command, **head, FAKE_GH_BASE=BASE)["permissionDecisionReason"], command)
        for command in ("gh pr merge 12 --squash", "gh api -X PUT repos/o/r/pulls/12/merge"):
            refused = self.hook(command, **head, FAKE_GH_BASE="main")
            self.assertIn("never into the default branch", refused["permissionDecisionReason"], command)
            unknown = self.hook(command, **head)
            self.assertIn("does not say its base branch", unknown["permissionDecisionReason"], command)

    def test_the_base_is_the_project_branch_not_the_default_branch(self):
        paths = loop_paths.resolve(self.repo, self.specs)
        item = loop_paths.read_item(self.spec)
        self.assertEqual(loop_gate.base_commit(self.repo, paths, item=item), self.project_tip)
        self.assertNotEqual(loop_gate.base_commit(self.repo, paths), self.project_tip)

    def test_a_project_branch_that_moved_is_refused_at_merge_and_a_moved_default_branch_is_not(self):
        self.git("checkout", "-q", "main")
        write(self.repo, "other.md", "main moved\n")
        self.commit("main moves")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        code, out, err = self.gate("merge", "--base", BASE)
        self.assertEqual(code, 0, out + err)
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "later.md", "another item merged\n")
        later = self.commit("another item")
        self.git("push", "-q", "origin", f"{later}:refs/heads/{BASE}")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        code, out, _ = self.gate("merge", "--base", BASE)
        self.assertEqual(code, 1)
        self.assertIn(f"base: origin/{BASE} has moved past this branch", out)

    def test_an_item_json_the_gate_cannot_trust_stops_the_check(self):
        path = os.path.join(self.spec, "item.json")
        for text in ("{", "[]", '{"item": "W001"}', json.dumps({"item": "W001", "base": "main", "approval": "a" * 64}),
                     json.dumps({"item": "W001", "base": BASE, "approval": "short"})):
            write(self.spec, "item.json", text)
            code, _, err = self.gate("pr", "--base", BASE)
            self.assertEqual(code, 2, text)
            self.assertIn("item.json", err, text)
        os.remove(path)

    def test_a_single_run_is_judged_as_before_whatever_base_it_names(self):
        code, shown, err = self.reserve("plain")
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(os.path.join(shown["spec folder"], "item.json")))
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], "main")
        self.assertEqual(self.gate("pr")[0], 0)
        self.assertEqual(self.gate("pr", "--base", "main")[0], 0)
        self.assertIsNone(self.hook("gh pr create --base main --fill"))
        self.assertIsNone(self.hook("gh pr create --fill"))

    def test_the_gate_installs_its_git_hooks_and_says_so(self):
        self.assertFalse(loop_gate.hooks_installed(self.repo))
        code, _, err = run_script("loop_gate.py", "git-hooks", "install", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        self.assertTrue(loop_gate.hooks_installed(self.repo))


class ItemsOneAfterAnother(ItemRepo):
    """Three hand-written items, each run by its own session, each merged into the project branch."""

    def test_three_items_merge_into_the_project_branch_and_none_can_reach_the_default_branch(self):
        self.link()
        for number, (slug, name) in enumerate((("export", "one"), ("import", "two"), ("share", "three")), 1):
            folder = self.item(slug, f"W00{number}")
            self.assertEqual(self.number, f"{number:03d}")
            self.build(folder, name)
            branch = f"loop/{self.number}-{slug}"
            for event in ("pr", "merge"):
                code, out, err = self.gate(event, "--base", BASE)
                self.assertEqual(code, 0, f"{name} {event}: {out}{err}")
            said = self.hook(f"gh pr create --base {BASE} --title '[{self.number}] x' --body b")
            self.assertIn(NO_PR, said["permissionDecisionReason"])
            self.assertIsNotNone(self.hook("gh pr create --base main --title x --body b"))
            self.assertEqual(self.gate("pr", "--base", "main")[0], 1)
            self.land(branch)
            self.git("checkout", "-q", "main")
        self.git("fetch", "-q", "origin")
        self.assertEqual(self.git("show", f"origin/{BASE}:src/export.py"), "def export(): return 'three'")
        self.assertEqual(self.git("ls-tree", "-r", "--name-only", "origin/main").splitlines(), ["README.md"])
        merges = self.git("log", "--merges", "--format=%s", f"origin/{BASE}").splitlines()
        self.assertEqual(len(merges), 3)


class ItemMergePolicy(ItemRepo):
    """merge_policy.py for an item: the lower bar for a project branch, and only for it."""

    def setUp(self):
        """An item on its branch, the hook seen, the git hooks installed, GitHub requiring a check on the branch."""
        super().setUp()
        self.git("remote", "set-url", "origin", "https://github.com/some-owner/reports.git")
        self.link()
        self.item(fetch=False)
        self.marker = self.seen()
        self.assertEqual(run_script("loop_gate.py", "git-hooks", "install", "--repo", self.repo, env=self.env)[0], 0)
        stand_in(self.bin, "gh", POLICY_GH)

    def seen(self, hours_ago=0):
        """Write the hook marker as the gate does: a call recorded for this repo some hours ago."""
        when = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours_ago)
        marker = {"repos": {self.repo: {"seen": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "calls": 1}}}
        return write(self.home, "hook-seen.json", json.dumps(marker) + "\n")

    def policy(self, branch=CHECKED, rules=(), *flags):
        """Run merge_policy.py with the stand-in gh answering as given; return its one line."""
        answers = {"branch": branch, "rules": list(rules), "repo": {"default_branch": "main"}, "rulesets": {}}
        code, out, err = run_script("merge_policy.py", "--repo", self.repo, *flags,
                                    env={**self.env, "FAKE_GH": json.dumps(answers)})
        self.assertEqual(code, 0, err)
        return out.strip()

    def commit_specs(self, message="change"):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def approve(self, preflight=PREFLIGHT, listed=True, approval=True):
        """Write and commit a preflight.md and an approval.json, then reserve a fresh item under them."""
        write(self.folder, "project/preflight.md", preflight)
        if approval:
            write(self.folder, "project/approval.json", approval_of(preflight, listed))
        else:
            os.remove(self.approval)
        self.commit_specs("approve")
        flags = [] if approval else ["--approval", "ab" * 32]
        code, shown, err = self.reserve("second", "--item", "W002", "--base", BASE, *flags)
        self.assertEqual(code, 0, err)
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], BASE)
        self.number = shown["spec number"]

    def test_auto_when_all_four_conditions_hold_with_no_verification_app_named(self):
        self.assertEqual(self.policy(), "merge policy: auto")
        ruleset = [{"type": "required_status_checks", "ruleset_id": 1, "parameters": {
            "required_status_checks": [{"context": "ci"}], "strict_required_status_checks_policy": False}}]
        self.assertEqual(self.policy(branch=UNCHECKED, rules=ruleset), "merge policy: auto")

    def test_each_missing_condition_is_pr_only_with_its_reason(self):
        self.assertIn("pr-only (GitHub requires no status check on project/demo)", self.policy(branch=UNCHECKED))
        self.seen(hours_ago=13)
        self.assertIn("no hook call for this repo in the last 12 hours", self.policy())
        os.remove(self.marker)
        self.assertIn("no hook call for this repo in the last 12 hours", self.policy())
        self.seen()
        os.remove(os.path.join(self.repo, ".git", "hooks", "pre-push"))
        self.assertIn("git hooks are not installed", self.policy())

    def test_the_pr_only_flag_overrides_an_item_that_would_be_auto(self):
        self.assertEqual(self.policy(), "merge policy: auto")
        self.assertEqual(self.policy(CHECKED, (), "--pr-only"), "merge policy: pr-only (asked for with --pr-only)")

    def test_a_hook_call_for_another_repo_or_a_marker_the_gate_did_not_write_does_not_count(self):
        marker = {"repos": {os.path.dirname(self.repo): {"seen": datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "calls": 1}}}
        write(self.home, "hook-seen.json", json.dumps(marker) + "\n")
        self.assertIn("no hook call for this repo in the last 12 hours", self.policy())
        for text in ("", "{}", '{"repos": "yes"}', '{"repos": {"%s": {"seen": "now"}}}' % self.repo):
            write(self.home, "hook-seen.json", text)
            self.assertIn("no hook call for this repo in the last 12 hours", self.policy(), text)

    def test_hooks_that_only_carry_the_marker_are_not_installed_hooks(self):
        gate = os.path.join(SCRIPTS, "loop_gate.py")
        for name in loop_gate.HOOK_CHECKS:
            write(os.path.join(self.repo, ".git", "hooks"), name,
                  f"#!/bin/sh\n{loop_gate.HOOK_MARK}\nGATE={gate}\nexit 0\n")
        self.assertIn("git hooks are not installed", self.policy())

    def test_the_merge_policy_comes_from_the_approved_preflight_and_not_from_the_settings(self):
        self.approve(preflight="# Preflight\n- Item merges: pr-only\n")
        self.assertIn("preflight.md does not say 'Item merges: auto'", self.policy())
        write(self.folder, "engineering-loop.md", SETTINGS + "- Item merges: [auto]\n- Merge policy: [auto]\n")
        self.assertIn("preflight.md does not say 'Item merges: auto'", self.policy())
        self.approve(preflight="# Preflight\n- Item merges: [auto]\n")
        write(self.folder, "engineering-loop.md", SETTINGS + "- Item merges: [pr-only]\n")
        self.assertEqual(self.policy(), "merge policy: auto")

    def test_a_settings_line_set_after_the_approval_does_not_make_an_item_auto(self):
        self.approve(preflight="# Preflight\n")
        write(self.folder, "engineering-loop.md", SETTINGS + "- Item merges: [auto]\n")
        self.assertIn("preflight.md does not say 'Item merges: auto'", self.policy())

    def test_an_approval_that_does_not_cover_the_preflight_is_pr_only(self):
        self.approve(listed=False)
        self.assertIn("approval.json does not list preflight.md", self.policy())
        self.approve(approval=False)
        self.assertIn("has no approval.json", self.policy())

    def test_a_preflight_edited_after_the_approval_is_pr_only_committed_or_not(self):
        write(self.folder, "project/preflight.md", PREFLIGHT + "- Budget: more\n")
        self.assertIn("preflight.md has uncommitted changes", self.policy())
        self.commit_specs("edit the preflight")
        self.assertIn("preflight.md is not the one approval.json lists", self.policy())

    def test_a_preflight_that_is_not_committed_is_pr_only(self):
        os.remove(os.path.join(self.folder, "project", "preflight.md"))
        self.commit_specs("drop the preflight")
        self.assertIn("preflight.md is not committed", self.policy())

    def test_an_item_json_that_changed_after_reserve_is_pr_only(self):
        write(self.spec_folder(), "item.json", json.dumps({"item": "W001", "base": "project/other",
                                                           "approval": "a" * 64}))
        self.assertIn("item.json may not change after reserve", self.policy())

    def test_a_single_run_is_not_helped_by_the_preflight(self):
        code, shown, err = self.reserve("plain")
        self.assertEqual(code, 0, err)
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], "main")
        write(self.folder, "engineering-loop.md", SETTINGS + "- Item merges: [auto]\n")
        self.assertEqual(self.policy(), "merge policy: pr-only (only a person merges into the default branch)")

    def test_a_malformed_item_json_is_pr_only(self):
        write(self.spec_folder(), "item.json", "{")
        self.assertIn("item.json is not usable", self.policy())

    def spec_folder(self):
        """Return the spec folder of the item's branch."""
        return os.path.join(self.folder, f"{self.number}-export" if self.number == "001" else
                            f"{self.number}-second")


FIXED = "item.json may not change after reserve"


class ItemJsonFixed(ItemRepo):
    """item.json is read from the specs repo's history: it cannot be deleted, edited or replaced to change the run."""

    def setUp(self):
        """Reserve an item, build it on its branch and verify it."""
        super().setUp()
        self.link()
        self.spec = self.item()
        self.build(self.spec, "export")
        self.path = os.path.join(self.spec, "item.json")
        with open(self.path, encoding="utf-8") as handle:
            self.first = json.load(handle)

    def commit_specs(self):
        """Commit whatever changed in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "change item.json", repo=self.specs)

    def refused_everywhere(self, base=BASE):
        """Check that a commit, push, pull request and merge are each refused with the fixed-item line."""
        for event in ("commit", "push", "pr", "merge"):
            code, out, err = self.gate(event, "--base", base)
            self.assertEqual((code, FIXED in out), (1, True), f"{event}: {out}{err}")
        self.assertIn(FIXED, self.hook(f"gh pr create --base {base} --fill")["permissionDecisionReason"])

    def test_an_untouched_item_json_is_silent_at_every_event(self):
        for event in ("commit", "push", "pr", "merge"):
            code, out, err = self.gate(event, "--base", BASE)
            self.assertEqual(code, 0, f"{event}: {out}{err}")
        self.assertNotIn(FIXED, self.hook(f"gh pr create --base {BASE} --fill")["permissionDecisionReason"])
        self.assertIsNone(self.hook("git status"))

    def test_a_deleted_item_json_does_not_turn_the_run_into_a_single_run(self):
        os.remove(self.path)
        self.refused_everywhere()
        code, out, _ = self.gate("pr", "--base", "main")
        self.assertEqual(code, 1)
        self.assertIn(FIXED, out)
        self.assertIn(FIXED, self.hook("gh pr create --base main --fill")["permissionDecisionReason"])
        self.commit_specs()
        self.refused_everywhere()
        self.assertEqual(self.gate("pr", "--base", "main")[0], 1)

    def test_a_deleted_item_json_in_a_renamed_folder_is_still_found_by_its_number(self):
        name = os.path.basename(self.spec)
        self.git("mv", f"{os.path.basename(self.folder)}/{name}", f"{os.path.basename(self.folder)}/{name[:4]}other",
                 repo=self.specs)
        os.remove(os.path.join(self.folder, f"{name[:4]}other", "item.json"))
        self.commit_specs()
        self.refused_everywhere()

    def test_an_edited_base_is_refused_and_the_edited_base_is_not_accepted(self):
        write(self.spec, "item.json", json.dumps({**self.first, "base": "project/other"}))
        self.refused_everywhere()
        self.refused_everywhere("project/other")
        self.commit_specs()
        self.refused_everywhere()
        self.refused_everywhere("project/other")

    def test_an_edited_item_or_approval_field_is_refused(self):
        for field, value in (("item", "W099"), ("approval", "c" * 64)):
            write(self.spec, "item.json", json.dumps({**self.first, field: value}))
            self.refused_everywhere()
            self.git("checkout", "-q", "--", ".", repo=self.specs)

    def test_an_item_json_written_by_hand_and_never_committed_is_refused(self):
        code, shown, err = self.reserve("plain")
        self.assertEqual(code, 0, err)
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], "main")
        write(shown["spec folder"], "item.json", json.dumps(self.first))
        code, out, _ = self.gate("pr", "--base", BASE)
        self.assertEqual(code, 1)
        self.assertIn(FIXED, out)

    def test_an_approval_that_is_not_the_committed_approval_json_is_refused(self):
        write(self.folder, "project/approval.json", '{"files": {}}\n')
        code, out, _ = self.gate("pr", "--base", BASE)
        self.assertEqual(code, 1)
        self.assertIn("approval.json has uncommitted changes", out)
        self.commit_specs()
        code, out, _ = self.gate("pr", "--base", BASE)
        self.assertEqual(code, 1)
        self.assertIn("approval is not the sha256 of the committed", out)

    def test_an_item_with_no_approval_json_is_refused_naming_it(self):
        os.remove(self.approval)
        self.commit_specs()
        for event in ("commit", "pr", "merge"):
            code, out, _ = self.gate(event, "--base", BASE)
            self.assertEqual(code, 1, event)
            self.assertIn("project/approval.json is missing", out)

    def test_a_project_file_edited_after_approval_is_refused_naming_the_file(self):
        write(self.folder, "project/preflight.md", PREFLIGHT + "- Item merges: pr-only\n")
        for committed in (False, True):
            for event in ("commit", "pr", "merge"):
                code, out, _ = self.gate(event, "--base", BASE)
                self.assertEqual(code, 1, f"{event} committed={committed}")
                self.assertIn("project/preflight.md was changed after approval", out)
            if not committed:
                self.commit_specs()

    def test_a_file_added_to_or_removed_from_the_project_folder_is_refused(self):
        write(self.folder, "project/rules.md", "new\n")
        self.assertIn("project/rules.md was added after approval", self.gate("commit", "--base", BASE)[1])
        os.remove(os.path.join(self.folder, "project", "rules.md"))
        os.remove(os.path.join(self.folder, "project", "preflight.md"))
        self.assertIn("project/preflight.md was approved and is now missing", self.gate("pr", "--base", BASE)[1])

    def test_an_approval_record_that_cannot_be_read_is_refused(self):
        write(self.folder, "project/approval.json", "not json")
        code, out, _ = self.gate("commit", "--base", BASE)
        self.assertEqual(code, 1)
        self.assertIn("is not an approval record", out)

    def test_a_project_folder_that_cannot_be_read_is_refused_not_crashed(self):
        with mock.patch.object(loop_gate.check_backlog, "approval_findings", side_effect=SystemExit(2)):
            found = loop_gate.rule_project_approved({"folder": self.folder})
        self.assertEqual(len(found), 1)
        self.assertIn("project approval: the project folder", found[0])

    def test_an_untouched_approved_folder_is_silent(self):
        for event in ("commit", "pr", "merge"):
            code, out, err = self.gate(event, "--base", BASE)
            self.assertEqual(code, 0, f"{event}: {out}{err}")


class ItemBaseNamed(ItemRepo):
    """The base a pull request names or changes: the last value counts, a conflict is refused, an edit is judged."""

    def setUp(self):
        """Reserve an item and build it; the stand-in gh knows the pull request's branch from the environment."""
        super().setUp()
        self.link()
        self.spec = self.item()
        self.build(self.spec, "export")
        self.head = {"FAKE_GH_HEAD": f"loop/{self.number}-export"}

    def refused(self, command, text, **env):
        """Check that the hook refuses a command, and that the reason holds the text."""
        answer = self.hook(command, **env)
        self.assertIsNotNone(answer, command)
        self.assertIn(text, answer["permissionDecisionReason"], command)

    def test_a_base_named_twice_with_different_values_is_refused(self):
        for command in (f"gh pr create --base {BASE} --base main --fill", f"gh pr create --base main --base {BASE}",
                        f"gh pr create -B {BASE} -B main", f"gh pr create --base={BASE} -B main",
                        f"gh pr create -B{BASE} --base main"):
            self.refused(command, "names its base branch more than once")

    def test_a_base_named_twice_with_one_value_or_once_is_refused_only_as_an_items_pull_request(self):
        for command in (f"gh pr create --base {BASE} --base {BASE} --fill", f"gh pr create -B {BASE} --base={BASE}",
                        f"gh pr create -B{BASE} --fill"):
            reason = self.hook(command)["permissionDecisionReason"]
            self.assertIn(NO_PR, reason, command)
            self.assertNotIn("more than once", reason, command)

    def test_the_last_base_is_the_one_judged_when_the_values_agree(self):
        self.refused("gh pr create --base main --base main", "item base:")

    def test_a_base_change_to_anything_but_the_item_base_is_refused(self):
        for command in ("gh pr edit --base main", "gh pr edit 12 --base main", "gh pr edit -B main",
                        "gh pr edit --base=other", f"gh pr edit --base {BASE} --base main", "gh pr edit -Bmain"):
            self.refused(command, "item base:", **self.head)
        self.refused("gh pr edit loop/%s-export --base main" % self.number, "item base:", **self.head)

    def test_a_base_change_to_the_item_base_and_edits_without_one_are_silent(self):
        for command in (f"gh pr edit --base {BASE}", f"gh pr edit 12 -B {BASE}", "gh pr edit 12 --title t",
                        "gh pr edit --add-label bug", f"gh pr edit 12 --body --base"):
            self.assertIsNone(self.hook(command, **self.head), command)

    def test_a_base_change_through_the_api_is_refused_unless_it_is_the_item_base(self):
        api = "gh api -X PATCH repos/o/r/pulls/12"
        for command in (f"{api} -f base=main", f"{api} -F base=main", f"{api} --raw-field base=main",
                        f"{api} --field=base=main", f"{api} -fbase=main", "gh api --method PATCH repos/o/r/pulls/12 "
                        "-f base=main", "gh api -XPATCH repos/o/r/pulls/12 -f base=main",
                        "gh api repos/o/r/pulls/12 -f base=main", f"{api} -f title=t -f base=main"):
            self.refused(command, "item base:", **self.head)
        for command in (f"{api} -f base={BASE}", f"{api} -f title=t", f"{api} -f body=base=main",
                        "gh api repos/o/r/pulls/12", "gh api -X GET repos/o/r/pulls/12 -f base=main"):
            self.assertIsNone(self.hook(command, **self.head), command)

    def test_a_base_change_from_a_file_is_refused(self):
        write(self.repo, "change.json", '{"base": "main"}')
        self.refused("gh api -X PATCH repos/o/r/pulls/12 --input change.json", "item base:", **self.head)
        write(self.repo, "change.json", '{"title": "t"}')
        self.assertIsNone(self.hook("gh api -X PATCH repos/o/r/pulls/12 --input change.json", **self.head))

    def test_a_pull_request_of_another_branch_is_not_the_loops_to_judge(self):
        self.assertIsNone(self.hook("gh pr edit 12 --base main", FAKE_GH_HEAD="feature/x"))

    def test_a_base_change_off_a_loop_branch_is_silent(self):
        self.git("checkout", "-q", "main")
        self.assertIsNone(self.hook("gh pr edit --base other"))


class SingleRunBaseChange(ItemRepo):
    """Without an item.json a run's pull request may not leave the default branch it was cut from."""

    def setUp(self):
        """Reserve a single run and cut its branch from main."""
        super().setUp()
        self.link()
        code, shown, err = self.reserve("plain")
        self.assertEqual(code, 0, err)
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], "main")
        self.head = {"FAKE_GH_HEAD": shown["branch"]}

    def test_a_base_change_away_from_the_default_branch_is_refused(self):
        for command in ("gh pr edit --base other", "gh pr edit 3 -B project/demo",
                        "gh api -X PATCH repos/o/r/pulls/3 -f base=other"):
            answer = self.hook(command, **self.head)
            self.assertIsNotNone(answer, command)
            self.assertIn("default branch main", answer["permissionDecisionReason"], command)

    def test_the_default_branch_and_edits_that_leave_the_base_alone_are_silent(self):
        for command in ("gh pr edit --base main", "gh pr edit 3 --title t", "gh pr create --base other --fill",
                        "gh api -X PATCH repos/o/r/pulls/3 -f base=main"):
            self.assertIsNone(self.hook(command, **self.head), command)


class HooksInstalled(ItemRepo):
    """loop_gate.hooks_installed() is true only for the files git-hooks install writes."""

    def setUp(self):
        """Install the hooks."""
        super().setUp()
        self.assertEqual(run_script("loop_gate.py", "git-hooks", "install", "--repo", self.repo, env=self.env)[0], 0)
        self.folder_of_hooks = os.path.join(self.repo, ".git", "hooks")

    def test_the_hooks_the_installer_wrote_are_installed(self):
        self.assertTrue(loop_gate.hooks_installed(self.repo))

    def test_a_hook_with_only_the_marker_and_the_gate_line_is_not(self):
        gate = loop_gate.shlex.quote(os.path.abspath(loop_gate.__file__))
        for name in loop_gate.HOOK_CHECKS:
            path = os.path.join(self.folder_of_hooks, name)
            with open(path, encoding="utf-8") as handle:
                original = handle.read()
            write(self.folder_of_hooks, name, f"#!/bin/sh\n{loop_gate.HOOK_MARK}\nGATE={gate}\nexit 0\n")
            self.assertFalse(loop_gate.hooks_installed(self.repo), name)
            write(self.folder_of_hooks, name, original + "# edited\n")
            self.assertFalse(loop_gate.hooks_installed(self.repo), name)
            write(self.folder_of_hooks, name, original)
            self.assertTrue(loop_gate.hooks_installed(self.repo), name)

    def test_a_missing_hook_is_not_installed(self):
        os.remove(os.path.join(self.folder_of_hooks, "commit-msg"))
        self.assertFalse(loop_gate.hooks_installed(self.repo))


class FeatureNamesBesideItems(ItemRepo):
    """Layout 2 adds feature names beside the layout-1 item ids; each item and branch rule is as it was."""

    def test_an_item_json_in_the_feature_shape_is_still_refused_by_the_layout_1_reader(self):
        shaped = json.dumps({"feature": "csv-export", "base": BASE, "split_content": "a" * 64,
                             "feature_content": "b" * 64})
        with self.assertRaises(loop_paths.NotSet):
            loop_paths.parse_item(shaped, "item.json")
        item = {"item": "W001", "base": BASE, "approval": "c" * 64}
        self.assertEqual(loop_paths.parse_item(json.dumps(item), "item.json"), item)

    def test_a_feature_name_is_not_an_item_id_and_an_item_id_is_a_feature_name_only_by_its_letters(self):
        self.assertIsNone(loop_paths.ITEM_ID.match("csv-export"))
        self.assertIsNone(loop_paths.FEATURE_NAME.match("W001"))  # upper case: the feature grammar is lower case
        self.assertTrue(loop_paths.FEATURE_NAME.match("w001"))

    def test_the_gate_reads_named_branches_since_the_grammar_piece_widened_it(self):
        for legacy in ("loop/003-csv-export", "loop/12-x"):
            self.assertTrue(loop_gate.BRANCH.match(legacy), legacy)
            self.assertTrue(loop_paths.FEATURE_BRANCH.match(legacy), legacy)
        self.assertTrue(loop_gate.BRANCH.match("loop/csv-export"))  # widened on purpose by P5a: was assertIsNone
        self.assertTrue(loop_paths.FEATURE_BRANCH.match("loop/csv-export"))

    def test_the_project_branch_pattern_and_base_are_as_they_were(self):
        self.assertTrue(loop_paths.PROJECT_BRANCH.match("project/release-1"))
        self.assertIsNone(loop_paths.PROJECT_BRANCH.match("project/Release 1"))
