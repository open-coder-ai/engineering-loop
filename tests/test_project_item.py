"""Tests for project mode's base branch: item.json, the gate's base and rule 6, and the merge policy for an item."""
import datetime
import hashlib
import json
import os
import sys
import tempfile

from helpers import SCRIPTS, RepoCase, run_script, stand_in, write
from test_loop_gate import SPEC, VERIFY
from test_merge_policy import FAKE_GH as POLICY_GH

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402

BASE = "project/demo"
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
APPROVAL = '{"files": {"brief.md": "x"}, "by": "a person"}\n'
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
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        self.approval = write(self.folder, "project/approval.json", APPROVAL)
        write(self.folder, "engineering-loop.md", "- Default branch: [main]\n- Item merges: [auto]\n")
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
        write(folder, "verify.md", VERIFY.replace("__STAMP__", stamp.strip()))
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
                         [".gitignore", f"{name}/001-export/claim", f"{name}/001-export/item.json"])
        self.assertEqual(self.git("status", "--porcelain", "--", f"{name}/001-export", repo=self.specs), "")

    def test_an_approval_hash_can_be_given_and_is_checked(self):
        sha = "ab" * 32
        code, shown, err = self.reserve("export", "--item", "W001", "--base", BASE, "--approval", sha)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(shown["spec folder"])["approval"], sha)
        code, _, err = self.reserve("other", "--item", "W002", "--base", BASE, "--approval", "abc")
        self.assertEqual(code, 2)
        self.assertIn("no approval to record", err)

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

    def test_the_hook_stays_silent_for_a_pull_request_into_the_project_branch(self):
        for command in (f"gh pr create --base {BASE} --fill", f"gh pr create --base={BASE} --fill",
                        f"gh pr create -B {BASE} --title t --body b"):
            self.assertIsNone(self.hook(command), command)

    def test_a_merge_is_judged_by_the_base_gh_reports_for_the_pull_request(self):
        head = {"FAKE_GH_HEAD": f"loop/{self.number}-export"}
        self.assertIsNone(self.hook("gh pr merge 12 --squash", **head, FAKE_GH_BASE=BASE))
        self.assertIsNone(self.hook("gh api -X PUT repos/o/r/pulls/12/merge", **head, FAKE_GH_BASE=BASE))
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
        os.remove(os.path.join(self.spec, "item.json"))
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
            self.assertIsNone(self.hook(f"gh pr create --base {BASE} --title '[{self.number}] x' --body b"))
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

    def policy(self, branch=CHECKED, rules=()):
        """Run merge_policy.py with the stand-in gh answering as given; return its one line."""
        answers = {"branch": branch, "rules": list(rules), "repo": {"default_branch": "main"}, "rulesets": {}}
        code, out, err = run_script("merge_policy.py", "--repo", self.repo,
                                    env={**self.env, "FAKE_GH": json.dumps(answers)})
        self.assertEqual(code, 0, err)
        return out.strip()

    def settings(self, text):
        """Replace the settings file."""
        write(self.folder, "engineering-loop.md", text)

    def test_auto_when_all_four_conditions_hold_with_no_verification_app_named(self):
        self.assertEqual(self.policy(), "merge policy: auto")
        ruleset = [{"type": "required_status_checks", "ruleset_id": 1, "parameters": {
            "required_status_checks": [{"context": "ci"}], "strict_required_status_checks_policy": False}}]
        self.assertEqual(self.policy(branch=UNCHECKED, rules=ruleset), "merge policy: auto")

    def test_each_missing_condition_is_pr_only_with_its_reason(self):
        self.assertIn("pr-only (GitHub requires no status check on project/demo)", self.policy(branch=UNCHECKED))
        self.settings("- Default branch: [main]\n- Item merges: [pr-only]\n")
        self.assertIn("does not say 'Item merges: auto'", self.policy())
        self.settings("- Default branch: [main]\n- Merge policy: [auto]\n")
        self.assertIn("does not say 'Item merges: auto'", self.policy())
        self.settings("- Default branch: [main]\n- Item merges: [auto]\n")
        self.seen(hours_ago=13)
        self.assertIn("no hook call for this repo in the last 12 hours", self.policy())
        os.remove(self.marker)
        self.assertIn("no hook call for this repo in the last 12 hours", self.policy())
        self.seen()
        os.remove(os.path.join(self.repo, ".git", "hooks", "pre-push"))
        self.assertIn("git hooks are not installed", self.policy())

    def test_an_item_never_gets_the_default_branch_policy(self):
        self.settings("- Default branch: [main]\n- Merge policy: [auto]\n- Verification check: [verify]\n"
                      "- Verification app: [15368]\n")
        self.assertIn("does not say 'Item merges: auto'", self.policy())

    def test_a_single_run_is_not_helped_by_the_item_line(self):
        os.remove(os.path.join(self.spec_folder(), "item.json"))
        self.settings("- Default branch: [main]\n- Item merges: [auto]\n")
        self.assertIn("does not say 'Merge policy: auto'", self.policy())

    def test_a_malformed_item_json_is_pr_only(self):
        write(self.spec_folder(), "item.json", "{")
        self.assertIn("item.json is not usable", self.policy())

    def spec_folder(self):
        """Return the spec folder of the item's branch."""
        return os.path.join(self.folder, f"{self.number}-export")
