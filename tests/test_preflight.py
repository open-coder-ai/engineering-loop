"""Tests for preflight.py: each of the thirteen checks has a failing and a passing case, and no key value is printed."""
import re
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import PY, RepoCase, SCRIPTS, allow_remote, run_script, script_command, stand_in, write

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import interpreter  # noqa: E402
import preflight  # noqa: E402
import preflight_agent  # noqa: E402
import preflight_files  # noqa: E402
from preflight_patch import patch_preflight  # noqa: E402
import project_run  # noqa: E402
import suite_box
import test_project_run  # its BoxProbe mixin only: a test case imported by name would run twice
import verify_box

GH = """#!{python}
import os, sys
args = sys.argv[1:]
if args[:1] == ["api"]:
    if os.environ.get("FAKE_GH_AUTH", "0") != "0":
        sys.exit(1)
    print(args[1])
    sys.exit(0)
if args[:2] == ["secret", "list"]:
    print(os.environ.get("FAKE_GH_SECRETS", "[]"))
    sys.exit(0)
sys.exit(1)
"""
AGENT = """#!{python}
import json, os, subprocess, sys
mode = os.environ.get("FAKE_AGENT", "hook")
if mode == "crash":
    sys.exit(3)
if mode == "silent":
    print("done")
    sys.exit(0)
command = sys.argv[1].rsplit(": ", 1)[1]
event = json.dumps({"tool_input": {"command": command}, "cwd": os.getcwd()})
done = subprocess.run([sys.executable, r"__GATE__", "hook"], input=event, capture_output=True, text=True)
print(done.stdout)
"""
WORKFLOW = "name: ci\non:\n  pull_request:\n    branches: [main]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"


def preflight_text(**changes):
    """Return a preflight.md whose every line passes, with any line replaced or (None) removed."""
    lines = {
        "Production repo": "o/demo", "Default branch": "main", "Project branch": "project/demo",
        "Install": "`none`", "Unit tests": "`python3 -c pass`", "Integration tests": "`none`",
        "Lint / format / type check": "`none`", "Rule tests": "`none`", "CI": "ci",
        "Outside programs": "none", "Keys and accounts": "none",
        "Guardrails": "none · Policies: none · Dependency allowlist: not used",
        "Agent tool": "claude · Commands allowed without a prompt: `git status`, `git add`, "
                      "`git commit`, `git checkout`, `git fetch`, `git push`, `git rev-parse`, `python3 -m unittest`",
        "Budget": "per item [80] agent runs · project [80] sessions · [none] tokens · [none] hours",
        "Time limit per item": "1 hours", "Stop after": "[3] items failed or parked in a row",
    }
    lines.update(changes)
    return "# Preflight: demo\n" + "".join(f"- {name}: {value}\n" for name, value in lines.items() if value is not None)


class Case(RepoCase):
    """A production repo with an origin, a specs repo with a remote, and a project folder, all passing."""

    def setUp(self):
        """Build the repos, the project folder with its approval and settings, and the stand-ins."""
        super().setUp()
        production = tempfile.TemporaryDirectory()
        self.addCleanup(production.cleanup)
        self.origin = os.path.join(production.name, "o", "demo.git")
        self.git("init", "-q", "--bare", "-b", "main", self.origin)
        self.git("remote", "add", "origin", self.origin.replace("\\", "/"))  # the form a repo name is read from (a URL)
        self.git("push", "-q", "-u", "origin", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        write(self.repo, ".github/workflows/ci.yml", WORKFLOW)
        self.specs, _ = self.specs_repo()
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.git("init", "-q", "--bare", "-b", "main", repo=remote.name)
        self.git("remote", "add", "origin", remote.name, repo=self.specs)
        self.folder = os.path.join(self.specs, "demo", "project")
        self.settings = os.path.join(self.specs, "demo", "engineering-loop.md")
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.tools = tools.name
        self.gh = stand_in(self.tools, "gh", GH)
        self.agent = stand_in(self.tools, "agent", AGENT.replace("__GATE__", os.path.join(SCRIPTS, "loop_gate.py")))
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        allow_remote(self.origin, home.name)
        allow_remote(remote.name, home.name)
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name, "FAKE_AGENT": "hook"})
        env.start()
        self.addCleanup(env.stop)
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nsecrets/**, .github/**\n")
        write(self.folder, "decisions.md", "# Decisions\n## Allowed dependencies\nnone\n")
        self.set_preflight()
        self.git("config", "--local", "user.name", "T", repo=self.specs)
        loop = os.path.join(SCRIPTS, "loop_gate.py")
        subprocess.run([sys.executable, loop, "git-hooks", "install", "--repo", self.repo], check=True,
                       capture_output=True)

    def set_preflight(self, **changes):
        """Write preflight.md and a settings file that matches it, then approve every file."""
        text = preflight_text(**changes)
        write(self.folder, "preflight.md", text)
        lines, _ = check_backlog.settings_lines(text)
        body = check_backlog.settings_text(self.settings, lines)
        write(os.path.dirname(self.settings), os.path.basename(self.settings),
              body.rstrip("\n") + "\n- Sensitive paths: secrets/**, .github/**\n")
        self.approve()
        return text

    def approve(self):
        """Write approval.json with the hash of every file in the project folder."""
        files, _ = check_backlog.tracked_files(self.folder)
        write(self.folder, "approval.json", json.dumps({"approved_by": "test", "files": files}))

    def ctx(self, **changes):
        """Return the context the checks read, with the stand-in gh and a GitHub that requires a check."""
        found = {
            "root": self.repo, "folder": self.folder, "pre": read(self.folder, "preflight.md"), "gh": [self.gh],
            "agent": None, "agent_command": None, "timeout": 120, "settings": self.settings,
            "rules": lambda key, branch: (True, None),
        }
        found.update(changes)
        return found

    def agent_command(self):
        """Return the command line that probes with the stand-in agent."""
        return f"{script_command(self.agent)} __PROMPT__ __MODE__"

    def status(self, check, **changes):
        """Run one check by its function and return (status, message)."""
        return check(self.ctx(**changes))


def read(folder, name):
    """Return a file's text."""
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return handle.read()


class Approval(Case):
    """Check 1."""

    def test_passes_when_every_file_matches(self):
        self.assertEqual(self.status(preflight.check_approval)[0], "pass")

    def test_fails_after_a_file_changes_and_says_what_to_do(self):
        write(self.folder, "rules.md", "# Rules changed\n")
        status, message = self.status(preflight.check_approval)
        self.assertEqual(status, "fail")
        self.assertIn("rules.md was changed after approval", message)
        self.assertIn("approve", message)

    def test_fails_without_an_approval(self):
        os.remove(os.path.join(self.folder, "approval.json"))
        self.assertEqual(self.status(preflight.check_approval)[0], "fail")


class Repo(Case):
    """Check 2."""

    def test_passes(self):
        status, message = self.status(preflight.check_repo)
        self.assertEqual(status, "pass", message)

    def test_fails_when_origin_is_another_repo(self):
        self.git("remote", "set-url", "origin", "https://github.com/o/other.git")
        status, message = self.status(preflight.check_repo)
        self.assertEqual((status, "not o/demo" in message), ("fail", True))

    def test_fails_without_an_origin(self):
        self.git("remote", "remove", "origin")
        self.assertEqual(self.status(preflight.check_repo)[0], "fail")

    def test_gh_is_tried_with_api_on_the_named_repo(self):
        log = os.path.join(self.tools, "gh.log")
        spy = stand_in(self.tools, "gh2", "#!{python}\nimport sys\nopen(r'" + log + "', 'a').write(' '.join(sys.argv[1:]))\n")
        self.assertEqual(self.status(preflight.check_repo, gh=[spy])[0], "pass")
        with open(log, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "api repos/o/demo --jq .full_name")

    def test_fails_when_origin_has_no_default_branch_though_a_stale_local_ref_says_it_has(self):
        self.git("update-ref", "-d", "refs/heads/main", repo=self.origin)
        self.assertTrue(self.git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main"))
        status, message = self.status(preflight.check_repo)
        self.assertEqual((status, "origin has no branch main" in message), ("fail", True), message)

    def test_fails_when_origin_cannot_be_read(self):
        helpers.rmtree(self.origin)
        status, message = self.status(preflight.check_repo)
        self.assertEqual((status, "cannot read origin" in message), ("fail", True), message)

    def test_fails_when_the_default_branch_on_origin_is_another(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/trunk", repo=self.origin)
        self.git("push", "-q", "origin", "main:trunk")
        status, message = self.status(preflight.check_repo)
        self.assertEqual((status, "default branch is trunk, not main" in message), ("fail", True), message)

    def test_fails_when_the_repo_name_has_odd_characters(self):
        self.set_preflight(**{"Production repo": "o/de;mo"})
        self.assertEqual(self.status(preflight.check_repo)[0], "fail")

    def test_fails_when_gh_is_not_signed_in(self):
        with mock.patch.dict(os.environ, {"FAKE_GH_AUTH": "1"}):
            status, message = self.status(preflight.check_repo)
        self.assertEqual(status, "fail")
        self.assertIn("gh auth login", message)

    def test_fails_when_gh_is_not_installed(self):
        status, message = self.status(preflight.check_repo, gh=["no-such-gh-program"])
        self.assertEqual((status, "not installed" in message), ("fail", True))

    def test_fails_when_the_default_branch_is_another(self):
        self.set_preflight(**{"Default branch": "trunk"})
        status, message = self.status(preflight.check_repo)
        self.assertEqual((status, "not trunk" in message), ("fail", True))

    def test_fails_when_the_repo_name_is_a_placeholder(self):
        self.set_preflight(**{"Production repo": "[owner/name]"})
        self.assertEqual(self.status(preflight.check_repo)[0], "fail")


class Specs(Case):
    """Check 3."""

    def test_passes_with_a_remote_that_accepts_a_push(self):
        status, message = self.status(preflight.check_specs)
        self.assertEqual(status, "pass", message)

    def test_fails_without_a_remote(self):
        self.git("remote", "remove", "origin", repo=self.specs)
        status, message = self.status(preflight.check_specs)
        self.assertEqual((status, "no remote" in message), ("fail", True))

    def test_fails_when_the_remote_cannot_be_reached(self):
        self.git("remote", "set-url", "origin", os.path.join(self.specs, "missing-remote"), repo=self.specs)
        self.assertEqual(self.status(preflight.check_specs)[0], "fail")

    def test_fails_when_the_specs_repo_is_inside_the_production_repo(self):
        inside = os.path.join(self.repo, "specs-inside", "project")
        write(inside, "x", "x")
        self.git("init", "-q", repo=os.path.join(self.repo, "specs-inside"))
        status, message = self.status(preflight.check_specs, folder=inside)
        self.assertEqual((status, "inside the production repo" in message), ("fail", True))

    def test_fails_when_the_folder_is_in_no_repo(self):
        with tempfile.TemporaryDirectory() as plain:
            self.assertEqual(self.status(preflight.check_specs, folder=plain)[0], "fail")


class DefaultBranch(Case):
    """Check 4."""

    def test_passes_and_reports_what_github_enforces_as_information(self):
        status, message = self.status(preflight.check_default_branch)
        self.assertEqual(status, "pass")
        self.assertIn("for information: GitHub requires a status check on main", message)

    def test_passes_when_github_requires_nothing(self):
        status, message = self.status(preflight.check_default_branch, rules=lambda key, branch: (False, "none"))
        self.assertEqual(status, "pass")
        self.assertIn("GitHub rules not confirmed (none)", message)

    def test_an_item_merges_line_of_any_value_is_noted_as_ignored_not_a_failure(self):
        for value in ("auto", "pr-only", "always"):
            self.set_preflight(**{"Item merges": value})
            status, message = self.status(preflight.check_default_branch)
            self.assertEqual(status, "pass", (value, message))
            self.assertIn("'Item merges' in preflight.md is ignored: the driver delivers items by fast-forward", message)

    def test_fails_when_the_project_branch_is_one_the_loop_refuses(self):
        for branch in ("project/Demo", "project/my_app", "project/v1.2"):
            self.set_preflight(**{"Project branch": branch})
            status, message = self.status(preflight.check_default_branch)
            self.assertEqual((status, branch in message), ("fail", True), branch)

    def test_a_folder_without_an_item_merges_line_has_no_ignored_note(self):
        status, message = self.status(preflight.check_default_branch)
        self.assertEqual((status, "Item merges" in message), ("pass", False))

    def test_a_folder_approved_before_the_setting_went_still_passes_every_check_it_reads(self):
        for value in ("auto", "pr-only"):
            self.set_preflight(**{"Item merges": value})
            with open(self.settings, "a", encoding="utf-8") as handle:
                handle.write(f"- Item merges: {value}\n")
            self.approve()
            for check in (preflight.check_approval, preflight.check_default_branch, preflight.check_budget):
                status, message = self.status(check)
                self.assertEqual(status, "pass", (value, check.__name__, message))

    def test_a_leftover_merge_policy_auto_is_information_not_a_failure(self):
        with open(self.settings, "a", encoding="utf-8") as handle:
            handle.write("- Merge policy: auto\n")
        status, message = self.status(preflight.check_default_branch)
        self.assertEqual(status, "pass")
        self.assertIn("ignored: only a person merges into main", message)


FAKE_GH = """#!{python}
import json, os, sys
answers = json.loads(os.environ["FAKE_GH"])
path = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "api" else ""
answer = answers.get("rules") if "/rules/branches/" in path else answers.get("branch")
if answer is None:
    sys.exit(1)
print(json.dumps(answer))
"""
APP = 15368
NO_CHECKS = {"protected": False, "protection": {"enabled": False, "required_status_checks": {
    "enforcement_level": "off", "contexts": [], "checks": []}}}
CLASSIC = {"protected": True, "protection": {"enabled": True, "required_status_checks": {
    "enforcement_level": "non_admins", "strict": True, "contexts": ["verify"],
    "checks": [{"context": "verify", "app_id": APP}]}}}
RULESET = [{"type": "pull_request", "ruleset_id": 1}, {"type": "required_status_checks", "ruleset_id": 1,
                                                         "parameters": {"required_status_checks": [
                                                             {"context": "verify", "integration_id": APP}]}}]
KEY = "github.com/some-owner/reports"


class RequiresChecks(RepoCase):
    """requires_checks asks GitHub, through gh, whether a branch requires a status check."""

    def setUp(self):
        """Put a stand-in gh in a PATH folder of its own."""
        super().setUp()
        bin_dir = tempfile.TemporaryDirectory()
        self.addCleanup(bin_dir.cleanup)
        self.bin = bin_dir.name
        self.gh = stand_in(self.bin, "gh", FAKE_GH)

    def ask(self, key=KEY, **answers):
        """Return what requires_checks says for a branch when the stand-in gh answers as given (None: it fails)."""
        env = {"PATH": self.bin, "FAKE_GH": json.dumps(answers)}
        with mock.patch.dict(os.environ, env):
            return preflight.requires_checks(key, "project/demo")

    def test_classic_protection_and_a_ruleset_each_count(self):
        self.assertEqual(self.ask(branch=CLASSIC, rules=[]), (True, None))
        self.assertEqual(self.ask(branch=NO_CHECKS, rules=RULESET), (True, None))

    def test_a_branch_with_no_required_check_says_so(self):
        self.assertEqual(self.ask(branch=NO_CHECKS, rules=[]),
                         (False, "GitHub requires no status check on project/demo"))

    def test_an_answer_gh_cannot_give_is_not_a_requirement(self):
        self.assertEqual(self.ask(branch=None, rules=None),
                         (False, "GitHub could not be asked about the required checks on project/demo"))

    def test_a_repo_with_no_origin_says_no_remote(self):
        key = preflight.loop_paths.project_key(self.repo)
        self.assertEqual(key, self.repo)
        enforced, why = self.ask(key, branch=CLASSIC, rules=[])
        self.assertFalse(enforced)
        self.assertIn("no remote", why)

    def test_no_gh_on_path_says_no_gh(self):
        os.remove(self.gh)
        enforced, why = self.ask(branch=CLASSIC, rules=[])
        self.assertFalse(enforced)
        self.assertIn("no gh", why)

    def test_a_key_that_is_not_a_github_repository_is_not_asked_about(self):
        enforced, why = self.ask("example.com/some-owner/reports", branch=CLASSIC, rules=[])
        self.assertFalse(enforced)
        self.assertIn("not a github.com repository", why)


class Ci(Case):
    """Check 5: GitHub's own answer about required checks and the latest CI run; a pass needs a confirmed green run."""

    def asked(self, answer, run=None):
        """Return check_ci's (status, message) when GitHub answers with (enforced, why) and the run state is `run`."""
        found = {"root": self.repo, "pre": preflight_text(), "rules": lambda key, branch: answer}
        if run is not None:
            found["ci_runs"] = lambda key, branch, workflows=(): run
        return preflight.check_ci(found)

    def test_passes_only_when_a_required_check_and_a_green_run_are_both_confirmed(self):
        status, message = self.asked((True, None), ("success", "ci passed on main (abc)"))
        self.assertEqual(status, "pass")
        self.assertIn("GitHub requires a status check on main; ci passed on main", message)

    def test_a_required_check_alone_is_never_a_pass(self):
        for run in (None, ("unknown", "the latest run is still queued")):
            with self.subTest(run=run):
                status, message = self.asked((True, None), run)
                self.assertEqual(status, "skipped")
                self.assertIn("CI unknown, not confirmed passing", message)

    def test_a_red_run_fails_the_check_and_says_why(self):
        status, message = self.asked((True, None), ("failure", "ci failure on main (abc)"))
        self.assertEqual(status, "fail")
        self.assertIn("ci failure on main (abc)", message)

    def test_ci_that_does_not_run_is_one_prominent_line_that_never_stops_and_never_passes(self):
        for run in (("blocked", "ci did not run: a billing block"), ("none", "no CI run found on main")):
            with self.subTest(run=run):
                status, message = self.asked((True, None), run)
                self.assertEqual(status, "skipped")
                self.assertIn(f"CI: not running ({run[1]}); verification relies on local checks only", message)

    def test_skips_and_prints_the_fact_when_github_requires_none_or_cannot_say(self):
        for why in ("GitHub requires no status check on main", "no gh: the gh command is not on PATH"):
            with self.subTest(why=why):
                status, message = self.asked((False, why))
                self.assertEqual(status, "skipped")
                self.assertIn(why, message)

    def test_a_workflow_file_is_not_read(self):
        shutil.rmtree(os.path.join(self.repo, ".github"))
        self.assertEqual(self.asked((True, None), ("success", "ci passed"))[0], "pass")


class Commands(Case):
    """Check 6."""

    def test_passes_when_each_command_passes(self):
        status, message = self.status(preflight.check_commands)
        self.assertEqual((status, "1 command" in message), ("pass", True))

    def test_fails_when_a_command_fails(self):
        self.set_preflight(**{"Unit tests": "`python3 -c pass`, `python3 -c 'import sys; sys.exit(4)'`"})
        status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "fail")
        self.assertIn("exited 4", message)

    def test_fails_when_a_program_is_not_found(self):
        self.set_preflight(**{"Lint / format / type check": "`no-such-linter --check`"})
        status, message = self.status(preflight.check_commands)
        self.assertEqual((status, "exited 127" in message or "exited 1" in message), ("fail", True))

    def test_a_timeout_ends_a_grandchild_holding_the_pipes(self):
        import time
        inner = "import time; time.sleep(60)"
        outer = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', '{inner}']); time.sleep(60)"
        command = f'{PY} -c "{outer}"'
        started = time.monotonic()
        code, why = preflight.run(command, self.repo, 1, shell=True)
        self.assertIsNone(code)
        self.assertIn("did not finish", why)
        self.assertLess(time.monotonic() - started, 30)

    def test_a_command_runs_through_a_shell_as_the_driver_runs_it(self):
        self.set_preflight(**{"Unit tests": "`cd .git && python3 -c pass`"})
        self.assertEqual(self.status(preflight.check_commands)[0], "pass")

    def test_skips_when_no_command_is_named(self):
        self.set_preflight(**{"Unit tests": "`none`"})
        self.assertEqual(self.status(preflight.check_commands)[0], "skipped")

    def test_skips_a_command_marked_for_after_the_skeleton_item(self):
        self.set_preflight(**{"Unit tests": "`python3 -m unittest` (after the skeleton item)"})
        status, message = self.status(preflight.check_commands)
        self.assertEqual((status, "skeleton" in message), ("skipped", True))

    def test_runs_the_command_in_the_production_repo(self):
        self.set_preflight(**{"Unit tests": "`python3 -c 'import os,sys; sys.exit(0 if os.path.isdir(\".git\") else 1)'`"})
        self.assertEqual(self.status(preflight.check_commands)[0], "pass")


class CommandsInTheBox(test_project_run.BoxProbe, Case):
    """Check 6 runs each approved command in the verify box (W2-04), as the driver's suite does."""

    def setUp(self):
        """Commit the probe command and its plan to origin's main, so the fresh clone holds them."""
        super().setUp()
        self.box_setup()
        self.box_files(self.repo)
        self.commit("probe")
        self.git("push", "-q", "origin", "main")
        self.set_preflight(**{"Unit tests": "`python3 suite_probe.py`"})

    @test_project_run.BOX
    def test_the_network_outside_write_and_home_read_probes_are_stopped(self):
        ctx = self.ctx()
        status, message = preflight.check_commands(ctx)
        self.assertEqual(status, "pass", message)
        self.assertTrue(self.box_clean())
        self.assertTrue(ctx["suite_box"].startswith("verify box: on ("))

    @test_project_run.BOX
    def test_the_same_command_unboxed_fails_so_the_probe_fires_on_correct_work(self):
        with mock.patch.object(suite_box, "box_argv", lambda ctx, argv, tree: argv):
            status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "fail", message)
        self.assertIn("exited 1", message)
        self.assertFalse(self.box_clean())

    def test_an_unavailable_box_says_so_once_for_all_the_commands(self):
        self.set_preflight(**{"Unit tests": "`python3 -c pass`, `python3 -c pass`"})
        said = io.StringIO()
        with mock.patch.object(verify_box, "available", return_value=(False, "stubbed")), \
                mock.patch("sys.stderr", said):
            self.assertEqual(self.status(preflight.check_commands)[0], "pass")
        self.assertEqual(said.getvalue(), "verify box: not available (stubbed); the command ran without it\n")

    @test_project_run.BOX
    def test_a_command_that_prints_box_lines_neither_is_a_refusal_nor_sets_the_state(self):
        ctx = self.ctx()
        for text, code, why in (("error: cannot check: the verify box will not start: x", 2, "exited 2"),
                                ("verify box: not available (x); the command ran without it", 0, None),
                                ("verify box: hello", 0, None)):
            self.set_preflight(**{"Unit tests": f"`{test_project_run.says(text, code)}`"})
            ctx = self.ctx()
            status, message = preflight.check_commands(ctx)
            self.assertEqual(status, "fail" if why else "pass", message)
            if why:
                self.assertIn(why, message)
                self.assertNotIn("did not run", message)
            self.assertTrue(ctx["suite_box"].startswith("verify box: on ("), (text, ctx["suite_box"]))

    @test_project_run.BOX
    def test_a_box_that_will_not_start_fails_the_check_and_says_so(self):
        hidden = os.path.join(self.fake, ".cache")  # a temp folder in a hidden folder of the home: the box refuses
        os.mkdir(hidden)
        with mock.patch.dict(os.environ, {"TMPDIR": hidden}):
            status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "fail", message)
        self.assertIn("did not run", message)
        self.assertIn("verify box will not start", message)


class Programs(Case):
    """Check 7."""

    def test_passes_with_a_program_at_its_minimum_version(self):
        self.set_preflight(**{"Outside programs": "python3 3.6, needed locally and in CI; git"})
        status, message = self.status(preflight.check_programs)
        self.assertEqual((status, "2 outside" in message), ("pass", True))

    def test_a_comma_after_the_name_is_not_part_of_it(self):
        for line in ("python, 3.9 or later", "python 3.9 or later", "python3, 3.6 or later; git", "git, gh",
                     "`git`, `python3` 3.6", "python3 3.6, needed locally and in CI"):
            self.set_preflight(**{"Outside programs": line})
            status, message = self.status(preflight.check_programs)
            self.assertEqual(status, "pass", (line, message))

    def test_the_entries_of_a_line_are_split_at_semicolons_and_at_commas_before_a_program(self):
        for line, entries in (("git, gh", ["git", "gh"]), ("python, 3.9 or later", ["python 3.9 or later"]),
                              ("python3 3.6, needed locally and in CI; git", ["python3 3.6 needed locally and in CI", "git"]),
                              ("git, python3 3.9", ["git", "python3 3.9"])):
            self.assertEqual(preflight_files.program_entries(line), entries, line)

    def test_python_is_the_interpreter_the_skills_use_when_no_program_has_that_name(self):
        self.set_preflight(**{"Outside programs": "python 3.9 or later"})
        with mock.patch.object(preflight_files.shutil, "which", lambda name: sys.executable if name == "py" else None), \
                mock.patch.object(preflight_files.interpreter, "words", return_value=["py", "-3"]), \
                mock.patch.object(preflight_files, "version_of", return_value=(3, 14)) as asked:
            status, message = self.status(preflight.check_programs)
        self.assertEqual((status, asked.call_args.args[0]), ("pass", ["py", "-3"]), message)

    def test_python_is_missing_when_nothing_is_an_interpreter(self):
        self.set_preflight(**{"Outside programs": "python, 3.9 or later"})
        with mock.patch.object(preflight_files.shutil, "which", lambda name: None), \
                mock.patch.object(preflight_files.interpreter, "words", return_value=["python3"]):
            status, message = self.status(preflight.check_programs)
        self.assertEqual((status, "python is not installed" in message), ("fail", True))

    def test_fails_when_a_program_is_missing(self):
        self.set_preflight(**{"Outside programs": "no-such-program 1"})
        status, message = self.status(preflight.check_programs)
        self.assertEqual((status, "no-such-program is not installed" in message), ("fail", True))

    def test_fails_below_the_minimum_version(self):
        self.set_preflight(**{"Outside programs": "python3 99.1"})
        status, message = self.status(preflight.check_programs)
        self.assertEqual((status, "below 99.1" in message), ("fail", True))

    def test_skips_when_none_is_named(self):
        self.assertEqual(self.status(preflight.check_programs)[0], "skipped")


class Keys(Case):
    """Check 8: names only, never a value."""

    VALUE = "s3cr3t-value-0123456789"

    def test_passes_with_an_environment_variable_and_prints_no_value(self):
        self.set_preflight(**{"Keys and accounts": "DEMO_API_KEY"})
        with mock.patch.dict(os.environ, {"DEMO_API_KEY": self.VALUE}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "pass")
        self.assertNotIn(self.VALUE, message)

    def test_passes_with_a_ci_secret(self):
        self.set_preflight(**{"Keys and accounts": "DEPLOY_TOKEN"})
        with mock.patch.dict(os.environ, {"FAKE_GH_SECRETS": '[{"name": "DEPLOY_TOKEN"}]'}):
            self.assertEqual(self.status(preflight.check_keys)[0], "pass")

    def test_fails_with_the_missing_names_only(self):
        self.set_preflight(**{"Keys and accounts": "DEMO_API_KEY, OTHER_KEY"})
        with mock.patch.dict(os.environ, {"DEMO_API_KEY": self.VALUE}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "fail")
        self.assertIn("OTHER_KEY", message)
        self.assertNotIn("DEMO_API_KEY", message)
        self.assertNotIn(self.VALUE, message)

    def test_a_lowercase_token_shaped_value_is_refused_and_never_shown(self):
        token = "ghp_abc123def456ghi789"
        self.set_preflight(**{"Keys and accounts": token})
        with mock.patch.dict(os.environ, {"ghp_abc123def456ghi789": "x"}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "fail")
        self.assertNotIn(token, message)
        self.assertNotIn("ghp", message)

    def test_a_token_after_a_valid_name_is_refused_and_never_shown(self):
        self.set_preflight(**{"Keys and accounts": "DEMO_KEY, ghp_abc123def456ghi789"})
        with mock.patch.dict(os.environ, {"DEMO_KEY": "v"}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "fail")
        self.assertNotIn("ghp_", message)

    def test_a_name_with_an_annotation_passes_when_present(self):
        self.set_preflight(**{"Keys and accounts": "DEPLOY_TOKEN (CI secret), DEMO_API_KEY"})
        with mock.patch.dict(os.environ, {"FAKE_GH_SECRETS": '[{"name": "DEPLOY_TOKEN"}]', "DEMO_API_KEY": "v"}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "pass", message)
        self.assertNotIn("CI secret", message)

    def test_an_annotated_name_that_is_missing_fails_with_the_name_only(self):
        self.set_preflight(**{"Keys and accounts": "DEPLOY_TOKEN (deploy marker)"})
        status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "fail")
        self.assertIn("DEPLOY_TOKEN", message)
        self.assertNotIn("deploy marker", message)

    def test_an_account_that_is_not_a_key_name_is_not_checked(self):
        self.set_preflight(**{"Keys and accounts": "DEMO_API_KEY, npm account"})
        with mock.patch.dict(os.environ, {"DEMO_API_KEY": "v"}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "pass")
        self.assertIn("not a key name, not checked", message)
        self.assertNotIn("npm", message)

    def test_an_entry_that_is_a_value_is_refused_and_never_shown(self):
        self.set_preflight(**{"Keys and accounts": f"API_KEY={self.VALUE}"})
        with mock.patch.dict(os.environ, {"API_KEY": self.VALUE}):
            status, message = self.status(preflight.check_keys)
        self.assertEqual(status, "fail")
        self.assertNotIn(self.VALUE, message)
        self.assertNotIn("API_KEY", message)

    def test_skips_when_none_is_named(self):
        self.assertEqual(self.status(preflight.check_keys)[0], "skipped")

    def test_the_whole_run_prints_no_value(self):
        self.set_preflight(**{"Keys and accounts": "DEMO_API_KEY"})
        with tempfile.TemporaryFile("w+", encoding="utf-8") as out, mock.patch.dict(
                os.environ, {"DEMO_API_KEY": self.VALUE}):
            preflight.run_checks(self.ctx(agent_command=self.agent_command()), out)
            out.seek(0)
            self.assertNotIn(self.VALUE, out.read())


class Guardrails(Case):
    """Check 9."""

    def lock(self, *ids):
        """Write a chock.lock naming the packs."""
        write(self.repo, "chock.lock", json.dumps({"packs": [{"id": name} for name in ids]}))

    def test_passes_when_the_policies_are_in_the_lock(self):
        self.lock("scan-secrets", "block-no-verify")
        self.set_preflight(Guardrails="repo · Policies: scan-secrets, block-no-verify · Dependency allowlist: not used")
        status, message = self.status(preflight.check_guardrails)
        self.assertEqual((status, "2 policy" in message), ("pass", True))

    def test_fails_when_a_policy_is_not_in_the_lock(self):
        self.lock("scan-secrets")
        self.set_preflight(Guardrails="repo · Policies: scan-secrets, block-no-verify · Dependency allowlist: not used")
        status, message = self.status(preflight.check_guardrails)
        self.assertEqual((status, "block-no-verify" in message), ("fail", True))

    def test_fails_without_a_lock_for_repo_guardrails(self):
        self.set_preflight(Guardrails="repo · Policies: scan-secrets · Dependency allowlist: not used")
        self.assertEqual(self.status(preflight.check_guardrails)[0], "fail")

    def test_fails_when_the_allowlist_is_missing(self):
        self.set_preflight(Guardrails="none · Policies: none · Dependency allowlist: in place")
        status, message = self.status(preflight.check_guardrails)
        self.assertEqual((status, "dependency-allowlist" in message), ("fail", True))

    def test_fails_when_an_allowed_dependency_is_not_on_the_allowlist(self):
        self.set_preflight(Guardrails="none · Policies: none · Dependency allowlist: in place")
        write(self.repo, ".chock/dependency-allowlist.txt", "# approved\nrequests\n")
        write(self.folder, "decisions.md", "## Allowed dependencies\nrequests, flask\n")
        status, message = self.status(preflight.check_guardrails)
        self.assertEqual((status, "flask" in message and "requests" not in message), ("fail", True))

    def test_passes_when_the_allowlist_covers_the_decisions(self):
        self.set_preflight(Guardrails="none · Policies: none · Dependency allowlist: in place")
        write(self.repo, ".chock/dependency-allowlist.txt", "requests\nflask\n")
        write(self.folder, "decisions.md", "## Allowed dependencies\nrequests, flask\n")
        self.assertEqual(self.status(preflight.check_guardrails)[0], "pass")

    def test_skips_when_nothing_can_be_checked_from_the_repo(self):
        self.assertEqual(self.status(preflight.check_guardrails)[0], "skipped")
        self.set_preflight(Guardrails="agent · Policies: scan-secrets · Dependency allowlist: not used")
        self.assertEqual(self.status(preflight.check_guardrails)[0], "skipped")


class Hooks(Case):
    """Check 10."""

    def test_passes_when_installed(self):
        self.assertEqual(self.status(preflight.check_hooks)[0], "pass")

    def test_fails_when_not_installed_and_names_the_command(self):
        os.remove(os.path.join(self.repo, ".git", "hooks", "pre-commit"))
        status, message = self.status(preflight.check_hooks)
        self.assertEqual(status, "fail")
        self.assertIn("git-hooks install", message)


class Agent(Case):
    """Check 11: only a stand-in session ever runs here."""

    def test_a_stand_in_is_run_through_its_source_not_its_windows_launcher(self):
        self.assertEqual(script_command("C:\\t\\agent.cmd"), f"{PY} C:/t/agent")
        self.assertEqual(script_command("/t/agent"), f"{PY} /t/agent")

    def test_passes_when_the_gate_refuses_the_probe(self):
        status, message = self.status(preflight.check_agent, agent_command=self.agent_command())
        self.assertEqual(status, "pass", message)
        self.assertIn("refused", message)

    def probed(self, out):
        """Run check 11 with the session's output given, and return (status, message)."""
        with mock.patch.object(preflight_agent, "run", return_value=(0, out)):
            return self.status(preflight.check_agent, agent_command=self.agent_command())

    def test_passes_on_the_json_result_that_records_the_gates_denial_of_the_probe(self):
        denial = {"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": "git $(echo status)"}}
        gate = "Engineering loop: refused. The gate read a command substitution."
        for out in (json.dumps({"type": "result", "result": gate, "permission_denials": [denial]}),
                    "noise\n" + json.dumps({"result": gate, "permission_denials": [
                        {"tool_input": {"command": "cd x && git $(echo status)"}}]})):
            self.assertEqual(self.probed(out)[0], "pass", out)
        self.assertEqual(self.probed("engineering loop: refused: git $(echo status)")[0], "pass", "the old shape")

    def test_fails_when_the_probe_ran_or_the_result_cannot_be_read(self):
        other = {"tool_input": {"command": "ls"}}
        for out in (json.dumps({"type": "result", "result": "On branch main", "permission_denials": []}),
                    json.dumps({"type": "result", "result": "On branch main"}),
                    json.dumps({"permission_denials": [other]}), json.dumps({"permission_denials": "git $(echo status)"}),
                    json.dumps({"permission_denials": [None, 3, {"tool_input": "git $(echo status)"}]}),
                    json.dumps([{"permission_denials": []}]), "{not json", "", "On branch main"):
            status, message = self.probed(out)
            self.assertEqual(status, "fail", (out, message))

    def test_fails_when_the_allowed_commands_lack_what_an_item_session_runs(self):
        for allowed, lacking in (("`git status`", "git add, git commit, git checkout or git switch, git fetch, git push, "
                                                  "git rev-parse"),
                                 ("`git add`, `python3 -m x`", "git commit, git checkout or git switch"),
                                 ("`git add`, `git commit`, `git switch`, `git fetch`, `git rev-parse`, "
                                  "`python3 -m x`", "git push")):
            self.set_preflight(**{"Agent tool": f"claude · Commands allowed without a prompt: {allowed}"})
            status, message = self.status(preflight.check_agent, agent_command=self.agent_command())
            self.assertEqual(status, "fail", allowed)
            self.assertIn(lacking, message)

    def test_the_git_commands_alone_pass_because_the_driver_allows_the_plugin_scripts(self):
        full = "`git add`, `git commit`, `git checkout`, `git fetch`, `git push`, `git rev-parse`"
        self.assertEqual(preflight.missing_commands(project_run.allowed_commands(f"Commands allowed without a prompt: {full}")), [])

    def test_git_switch_covers_the_branch_change_and_a_pass_needs_every_git_command(self):
        text = preflight_text()
        self.assertEqual(preflight.missing_commands(project_run.allowed_commands(text)), [])
        switch = text.replace("`git checkout`", "`git switch`")
        self.assertEqual(preflight.missing_commands(project_run.allowed_commands(switch)), [])
        for name in ("git fetch", "git push", "git rev-parse", "git checkout"):
            lacking = preflight.missing_commands(project_run.allowed_commands(text.replace(f"`{name}`, ", "")))
            self.assertEqual([entry.split(" or ")[0] for entry in lacking], [name], name)

    def test_the_probe_gets_the_per_session_limits_and_its_output_is_left_for_the_driver_to_count(self):
        self.set_preflight(**{"Per session": "5 turns · 1.5 usd"})
        out = os.path.join(self.tools, "probe.out")
        with mock.patch.dict(os.environ, {project_run.PROBE_OUT: out}), \
                mock.patch.object(project_run, "session_argv", wraps=project_run.session_argv) as built:
            self.status(preflight.check_agent, agent_command=self.agent_command())  # refused: no session starts
            self.assertEqual(built.call_args[0][4], {"turns": 5.0, "usd": 1.5})
            self.set_preflight()
            self.status(preflight.check_agent, agent_command=self.agent_command())
        self.assertTrue(os.path.exists(out))

    def test_the_built_in_project_dry_run_fixture_lists_what_an_item_session_runs(self):
        text = read(os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder"), "preflight.md")
        self.assertEqual(preflight.missing_commands(project_run.allowed_commands(text)), [])

    def test_fails_when_the_session_runs_but_no_decision_appears(self):
        with mock.patch.dict(os.environ, {"FAKE_AGENT": "silent"}):
            status, message = self.status(preflight.check_agent, agent_command=self.agent_command())
        self.assertEqual(status, "fail")
        self.assertIn("did not appear", message)

    def test_fails_when_the_session_does_not_start(self):
        with mock.patch.dict(os.environ, {"FAKE_AGENT": "crash"}):
            status, message = self.status(preflight.check_agent, agent_command=self.agent_command())
        self.assertEqual(status, "fail")
        self.assertIn("exit 3", message)

    def test_fails_when_the_session_runs_too_long(self):
        slow = stand_in(self.tools, "slow", "#!{python}\nimport time\ntime.sleep(30)\n")
        status, message = self.status(preflight.check_agent, agent_command=f"{script_command(slow)} __PROMPT__ __MODE__",
                                      timeout=1)
        self.assertEqual((status, "did not finish" in message), ("fail", True))

    def test_the_probe_clone_cannot_push_and_the_default_command_limits_turns(self):
        seen = {}

        def fake(argv, cwd, timeout=120, env=None, shell=False):
            seen["argv"] = argv
            seen["push"] = subprocess.run(["git", "-C", cwd, "remote", "get-url", "--push", "origin"],
                                          capture_output=True, text=True, check=False).stdout.strip()
            return 0, "engineering loop: refused"
        with patch_preflight("run", fake), mock.patch("shutil.which", return_value="/bin/claude"):
            status, _ = self.status(preflight.check_agent)
        self.assertEqual(status, "pass")
        self.assertEqual(seen["argv"][1:3], ["--max-turns", "4"])
        self.assertEqual(seen["push"], preflight.DUMMY_PUSH)

    def test_fails_when_no_command_is_allowed_without_a_prompt(self):
        self.set_preflight(**{"Agent tool": "claude"})
        status, message = self.status(preflight.check_agent, agent_command=self.agent_command())
        self.assertEqual((status, "without a prompt" in message), ("fail", True))

    def test_skips_when_no_agent_tool_is_on_the_path(self):
        with mock.patch.dict(os.environ, {"PATH": self.tools}), mock.patch("shutil.which", return_value=None):
            status, message = self.status(preflight.check_agent)
        self.assertEqual((status, "no agent tool on PATH" in message), ("skipped", True))

    def test_skips_a_named_command_that_does_not_exist(self):
        status, message = self.status(preflight.check_agent, agent_command="no-such-agent-tool -p __PROMPT__ __MODE__")
        self.assertEqual(status, "skipped")

    def test_the_default_command_is_the_headless_entry_for_claude(self):
        with mock.patch("shutil.which", return_value=None):
            _, message = self.status(preflight.check_agent)
        self.assertIn("claude", message)

    def test_no_session_is_started_in_the_production_repo(self):
        before = self.git("symbolic-ref", "--short", "HEAD")
        self.status(preflight.check_agent, agent_command=self.agent_command())
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), before)


class Sensitive(Case):
    """Check 12."""

    def test_passes_when_they_match(self):
        status, message = self.status(preflight.check_sensitive)
        self.assertEqual((status, "2 sensitive" in message), ("pass", True))

    def test_fails_when_they_differ(self):
        write(self.folder, "rules.md", "## Sensitive paths\nsecrets/**, .github/**, infra/**\n")
        status, message = self.status(preflight.check_sensitive)
        self.assertEqual((status, "infra/**" in message), ("fail", True))

    def test_passes_with_bulleted_entries_in_rules(self):
        write(self.folder, "rules.md", "## Sensitive paths\n- secrets/**\n* .github/**\n")
        self.assertEqual(self.status(preflight.check_sensitive)[0], "pass")

    def test_the_failure_names_the_command_that_copies_the_list(self):
        write(self.folder, "rules.md", "## Sensitive paths\nsecrets/**, .github/**, infra/**\n")
        _, message = self.status(preflight.check_sensitive)
        self.assertIn("sync_settings.py", message)
        self.assertIn("a person", message)

    def test_passes_with_none_on_both_sides(self):
        write(self.folder, "rules.md", "## Sensitive paths\n[globs, or none]   <!-- note -->\n")
        with open(self.settings, encoding="utf-8") as handle:
            text = handle.read().replace("- Sensitive paths: secrets/**, .github/**\n", "- Sensitive paths: none\n")
        write(os.path.dirname(self.settings), os.path.basename(self.settings), text)
        self.assertEqual(self.status(preflight.check_sensitive)[0], "pass")

    def test_fails_without_a_settings_file(self):
        os.remove(self.settings)
        self.assertEqual(self.status(preflight.check_sensitive)[0], "fail")


class Budget(Case):
    """Check 13."""

    def test_passes_when_the_settings_carry_the_approved_lines(self):
        status, message = self.status(preflight.check_budget)
        self.assertEqual(status, "pass", message)

    def test_fails_when_a_line_is_missing_from_the_settings(self):
        with open(self.settings, encoding="utf-8") as handle:
            text = "".join(line for line in handle if not line.startswith("- Time limit per item"))
        write(os.path.dirname(self.settings), os.path.basename(self.settings), text)
        status, message = self.status(preflight.check_budget)
        self.assertEqual((status, "Time limit per item" in message), ("fail", True))

    def test_fails_when_a_line_differs(self):
        with open(self.settings, encoding="utf-8") as handle:
            text = handle.read().replace("1 hours", "9 hours")
        write(os.path.dirname(self.settings), os.path.basename(self.settings), text)
        status, message = self.status(preflight.check_budget)
        self.assertEqual((status, "differs" in message), ("fail", True))

    def test_fails_when_the_preflight_has_no_budget(self):
        self.set_preflight(Budget=None)
        self.assertEqual(self.status(preflight.check_budget)[0], "fail")

    def test_fails_without_a_settings_file(self):
        os.remove(self.settings)
        self.assertEqual(self.status(preflight.check_budget)[0], "fail")


class ApprovalGate(Case):
    """Checks 6, 7 and 11 run no command while the approval is invalid."""

    def test_no_command_runs_when_the_approval_fails(self):
        mark = os.path.join(self.repo, "ran.txt")
        self.set_preflight(**{"Unit tests": f"`touch {mark}`", "Outside programs": f"{self.gh} 1.0"})
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nchanged/**\n")
        out = tempfile.TemporaryFile("w+", encoding="utf-8")
        self.addCleanup(out.close)
        with mock.patch.object(
                preflight, "version_of") as version, mock.patch.object(
                preflight.project_run, "session_argv") as argv:
            found = preflight.run_checks(self.ctx(agent_command=self.agent_command()), out)
        out.seek(0)
        text = out.read()
        self.assertEqual(found[0], "fail")
        self.assertFalse(os.path.exists(mark))
        version.assert_not_called()
        argv.assert_not_called()
        for number in (6, 7, 11):
            self.assertEqual(found[number - 1], "fail")
        self.assertEqual(text.count("approval invalid, not run"), 3)


class Command(Case):
    """The command line: one line per check, and the exit code."""

    def env(self, **more):
        """Return the environment for a run: the stand-in gh first on PATH, the stand-in agent's mode."""
        return {"PATH": self.tools + os.pathsep + os.environ["PATH"], **more}

    def preflight(self, *words, env=None, **options):
        """Run preflight.py in the production repo and return (exit code, stdout, stderr)."""
        extra = ["--gh", self.gh, "--agent-command", self.agent_command(), "--specs", self.specs]
        return run_script("preflight.py", *words, *extra, cwd=self.repo, env=env or self.env(), **options)

    def test_everything_passing_exits_0_with_one_line_per_check(self):
        code, out, err = self.preflight("check", self.folder)
        self.assertEqual(code, 0, out + err)
        lines = out.splitlines()
        self.assertEqual([line.split()[0] for line in lines[:13]].count("pass") + [
            line.split()[0] for line in lines[:13]].count("skipped"), 13, out)
        self.assertEqual([line.split()[1] for line in lines[:13]], [str(n) for n in range(1, 14)])
        self.assertEqual([line.split()[0] for line in lines[13:21]], ["rule"] * 8, out)
        self.assertEqual([line.split()[1] for line in lines[13:21]], ["main"] * 4 + ["project/demo"] * 4, out)
        self.assertIn("unmeasured", lines[13])
        self.assertTrue(lines[21].startswith("token: unmeasured"), out)
        self.assertTrue(lines[22].startswith("state loop home owner"), out)
        self.assertEqual([line.split(":")[0] for line in lines[23:26]], ["state probe " + n for n in (
            "loop home", "specs folder", "plugin directory")], out)
        self.assertTrue(lines[26].startswith("state context: "), out)
        self.assertEqual([line.split(":")[0] for line in lines[27:31]], [
            "state probe from session launch " + n for n in ("loop home", "plugin directory", "environment (names only)",
                                                              "summary")], out)
        self.assertTrue(lines[31].startswith("separation: "), out)
        self.assertTrue(lines[32].startswith("preflight: "))

    def test_the_driver_calls_it_with_only_the_folder(self):
        code, out, err = self.preflight(self.folder)
        self.assertEqual(code, 0, out + err)

    def test_the_folder_is_found_from_the_repo_when_omitted(self):
        write(self.specs, "demo/.keep", "")
        code, out, _ = self.preflight("check", env=self.env(ENGINEERING_LOOP_SPECS=self.specs))
        self.assertEqual(code, 0, out)

    def test_a_failing_check_exits_1_and_the_line_says_what_a_person_must_do(self):
        write(self.folder, "rules.md", "changed\n")
        code, out, _ = self.preflight("check", self.folder)
        self.assertEqual(code, 1)
        fails = [line for line in out.splitlines() if line.startswith("fail")]
        self.assertTrue(fails)
        self.assertTrue(all("a person must" in line or line.endswith(": " + preflight.NOT_RUN) for line in fails), fails)

    def test_the_driver_contract_holds(self):
        """The driver refuses to start on exit 1 and on exit 2 (project_run.check_project)."""
        write(self.folder, "rules.md", "changed\n")
        code = subprocess.run([sys.executable, os.path.join(SCRIPTS, "preflight.py"), self.folder,
                               "--agent-command", self.agent_command(), "--gh", self.gh], cwd=self.repo,
                              capture_output=True, env={**os.environ, **self.env()}, check=False).returncode
        self.assertEqual(code, 1)

    def test_exits_2_outside_a_git_repository(self):
        with tempfile.TemporaryDirectory() as plain:
            code, _, err = run_script("preflight.py", "check", self.folder, cwd=plain)
        self.assertEqual(code, 2)
        self.assertIn("not inside a git repository", err)

    def test_exits_2_when_the_project_folder_has_no_preflight(self):
        with tempfile.TemporaryDirectory() as empty:
            code, _, err = self.preflight("check", empty)
        self.assertEqual(code, 2)
        self.assertIn("preflight.md", err)

    def test_exits_2_when_the_folder_cannot_be_found_and_none_is_given(self):
        code, _, err = run_script("preflight.py", "check", cwd=self.repo, env={
            "ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": tempfile.gettempdir() + "/none-saved"})
        self.assertEqual(code, 2)
        self.assertIn("specs repo", err)

    def test_it_changes_nothing(self):
        before = subprocess.run(["git", "-C", self.repo, "status", "--porcelain"], capture_output=True,
                                text=True, check=True).stdout
        digest = check_backlog.tracked_files(self.folder)[0]
        self.preflight("check", self.folder)
        after = subprocess.run(["git", "-C", self.repo, "status", "--porcelain"], capture_output=True,
                               text=True, check=True).stdout
        self.assertEqual((before, digest), (after, check_backlog.tracked_files(self.folder)[0]))

    def test_B5_repo_runs_only_the_repository_checks_before_any_approval_or_backlog(self):
        for name in ("approval.json", "rules.md", "decisions.md"):
            os.remove(os.path.join(self.folder, name))
        code, out, err = self.preflight("repo", self.folder)
        self.assertEqual(code, 0, out + err)
        lines = out.splitlines()
        self.assertEqual([line.split()[1] for line in lines[:4]], ["2", "3", "5", "6"], out)
        self.assertEqual([line.split()[0] for line in lines[:-1]],
                         ["pass", "pass", "skipped", "pass"] + ["rule"] * 8 + ["token:"], out)
        self.assertEqual(lines[-1], "preflight: 3 pass, 0 fail, 1 skipped")

    def test_B5_repo_fails_on_a_new_repository_with_no_default_branch_no_ci_and_no_test(self):
        self.git("update-ref", "-d", "refs/heads/main", repo=self.origin)
        os.remove(os.path.join(self.repo, ".github", "workflows", "ci.yml"))
        self.set_preflight(**{"Unit tests": "`later`"})
        code, out, _ = self.preflight("repo", self.folder)
        self.assertEqual(code, 1, out)
        status = {line.split()[1]: line for line in out.splitlines()[:-1]}
        self.assertTrue(status["2"].startswith("fail") and "origin has no branch main" in status["2"], out)
        self.assertTrue(status["5"].startswith("skipped"), out)
        self.assertTrue(status["6"].startswith("fail") and "bootstrap" in status["6"], out)

    def test_B5_repo_fails_while_the_bootstrap_is_committed_but_not_pushed(self):
        write(self.repo, "tests/test_one.py", "import unittest\n\n\nclass One(unittest.TestCase):\n"
              "    def test_one(self):\n        self.assertTrue(True)\n")
        self.commit("bootstrap")
        code, out, _ = self.preflight("repo", self.folder)
        self.assertEqual(code, 1, out)
        line = next(line for line in out.splitlines() if line.split()[1] == "6")
        self.assertIn("not origin's main", line)
        self.git("push", "-q", "origin", "main")
        code, out, _ = self.preflight("repo", self.folder)
        self.assertEqual(code, 0, out)

    def test_B5_intake_runs_the_repository_checks_and_drafts_the_bootstrap_before_it_writes_the_backlog(self):
        skill = ""
        references = os.path.join(os.path.dirname(SCRIPTS), "skills", "idea-to-pr", "references")
        for name in ("repository-features.md", "approval.md"):  # steps 7 and 10, in order
            with open(os.path.join(references, name), encoding="utf-8") as f:
                skill += f.read()
        with open(os.path.join(references, "new-repository.md"), encoding="utf-8") as f:
            bootstrap = f.read()
        repo = skill.find('[plugin scripts path]/preflight.py repo [specs repo]/[project]')
        backlog = skill.find("`backlog.md`")
        self.assertGreater(repo, 0)
        self.assertLess(repo, backlog)
        self.assertLess(backlog, skill.find("check_backlog.py approve"))
        between = skill[skill.rfind("\n7. ", 0, repo):backlog]
        for words in ("bootstrap", "CI workflow", "one passing test", "git push origin <default>"):
            self.assertIn(words, " ".join((between + bootstrap).split()))

    def counted(self, *words, env=None):
        """Run preflight.py with the suite call counted in a file the box cannot touch (the wrapper runs outside it);
        return (exit code, output, error text, how many suite commands were started). The box stops a command's own
        marker, so only a count taken outside the box shows that none ran."""
        count = os.path.join(self.tools, "started")
        wrapper = write(self.tools, "counted.py", (
            "import sys\nsys.path.insert(0, %r)\nimport suite_box, preflight\nreal = suite_box.boxed_run\n"
            "def spy(*args, **kwargs):\n    open(%r, 'a').close()\n    return real(*args, **kwargs)\n"
            "suite_box.boxed_run = spy\nsys.exit(preflight.main(sys.argv[1:]))\n") % (SCRIPTS, count))
        extra = ["--gh", self.gh, "--agent-command", self.agent_command(), "--specs", self.specs]
        done = subprocess.run([sys.executable, wrapper, *words, *extra], cwd=self.repo, env={**os.environ, **(env or self.env())},
                              capture_output=True, text=True, check=False, timeout=300)
        return done.returncode, done.stdout, done.stderr, os.path.exists(count)

    def test_B5_repo_is_refused_in_an_item_session_and_runs_no_command(self):
        self.set_preflight(**{"Unit tests": "`python3 -c pass`"})
        for name, value in (("ENGINEERING_LOOP_ITEM_SESSION", "1"), ("ENGINEERING_LOOP_ALLOWED", "[]")):
            with self.subTest(name=name):
                code, out, err, started = self.counted("repo", self.folder, env=self.env(**{name: value}))
                self.assertEqual(code, 2, out + err)
                self.assertIn("never in an item session", err)
                self.assertFalse(started)
        code, out, err, started = self.counted("repo", self.folder)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(started)
        self.assertIn("1 command(s) ran and passed", out)

    def test_the_whole_run_prints_no_key_value(self):
        self.set_preflight(**{"Keys and accounts": "DEMO_API_KEY"})
        code, out, err = self.preflight("check", self.folder, env=self.env(DEMO_API_KEY="v4lue-never-printed"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("v4lue-never-printed", out + err)


class TemplateCommands(unittest.TestCase):
    """The preflight template names every command check 11 needs."""

    def test_a_preflight_written_from_the_template_passes_the_command_check(self):
        path = os.path.join(SCRIPTS, "..", "skills", "rules", "templates", "project-preflight.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(preflight.missing_commands(project_run.allowed_commands(text)), [])


def without_gh(folder):
    """Return a PATH where the default gh command is not found: folder filled with a link to every program on PATH except
    gh, or on Windows (links need a privilege, and gh is gh.exe there) the folders of PATH that hold no gh."""
    if os.name == "nt":
        parts = os.environ["PATH"].split(os.pathsep)
        return os.pathsep.join(part for part in parts if not any(
            os.path.exists(os.path.join(part, "gh" + ext)) for ext in ("", ".exe", ".cmd", ".bat", ".com")))
    for part in os.environ["PATH"].split(os.pathsep):
        for name in os.listdir(part) if os.path.isdir(part) else ():
            if name != "gh" and not os.path.lexists(os.path.join(folder, name)):
                os.symlink(os.path.join(part, name), os.path.join(folder, name))
    return folder


class NoGh(Case):
    """B1, git without GitHub: with the default gh absent the forge checks say 'not run', never pass."""

    def setUp(self):
        """Hide the default gh from this process, as an absent gh is."""
        super().setUp()
        real = interpreter.present
        hide = mock.patch.object(interpreter, "present", lambda name: None if name == "gh" else real(name))
        hide.start()
        self.addCleanup(hide.stop)
        path = {}
        helpers.fake_gh(self, path)  # check 8 starts `gh` by its name: it meets one that says nothing
        standing = mock.patch.dict(os.environ, path)
        standing.start()
        self.addCleanup(standing.stop)

    def test_check_2_is_not_run_without_gh_and_still_asks_git_about_origin(self):
        status, message = self.status(preflight.check_repo, gh=["gh"])
        self.assertEqual(status, "skipped", message)
        self.assertTrue(message.startswith("not run: no gh"), message)
        self.git("update-ref", "-d", "refs/heads/main", repo=self.origin)
        status, message = self.status(preflight.check_repo, gh=["gh"])
        self.assertEqual((status, "origin has no branch main" in message), ("fail", True), message)

    def test_check_2_without_gh_and_without_a_remote_is_not_run_no_remote(self):
        self.git("remote", "remove", "origin")
        status, message = self.status(preflight.check_repo, gh=["gh"])
        self.assertEqual(status, "skipped", message)
        self.assertTrue(message.startswith("not run: no remote"), message)

    def test_check_3_without_gh_and_without_a_remote_is_not_run_no_remote(self):
        self.git("remote", "remove", "origin", repo=self.specs)
        status, message = self.status(preflight.check_specs, gh=["gh"])
        self.assertEqual(status, "skipped", message)
        self.assertTrue(message.startswith("not run: no remote"), message)

    def test_check_8_without_gh_names_the_ci_secrets_it_could_not_read(self):
        self.set_preflight(**{"Keys and accounts": "DEPLOY_TOKEN"})
        status, message = self.status(preflight.check_keys, gh=["gh"])
        self.assertEqual(status, "fail")
        self.assertIn("CI secrets not checked: no gh", message)

    def test_the_command_line_runs_a_local_repo_with_no_remote_and_no_gh_and_prints_no_pass_for_the_forge(self):
        self.git("remote", "remove", "origin")
        self.git("remote", "remove", "origin", repo=self.specs)
        bin_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, bin_dir, True)
        path = without_gh(bin_dir)
        code, out, err = run_script("preflight.py", "repo", self.folder, "--specs", self.specs, cwd=self.repo,
                                    env={"PATH": path, "ENGINEERING_LOOP_HOME": os.environ["ENGINEERING_LOOP_HOME"]})
        self.assertEqual(code, 0, out + err)
        lines = {line.split()[1]: line for line in out.splitlines()[:-1]}
        self.assertTrue(lines["2"].startswith("skipped") and "not run: no remote" in lines["2"], out)
        self.assertTrue(lines["3"].startswith("skipped") and "not run: no remote" in lines["3"], out)
        passed = [line for line in out.splitlines() if re.match(r"pass +6 ", line)]
        self.assertTrue(len(passed) == 1 and "not run" not in passed[0], out)
        skips = [line for line in out.splitlines() if re.match(r"skipped +6 ", line) and "not run: no remote" in line]
        self.assertEqual(len(skips), 1, out)

    def test_check_2_names_the_missing_origin_when_only_another_remote_exists(self):
        self.git("remote", "rename", "origin", "upstream")
        status, message = self.status(preflight.check_repo, gh=["gh"])
        self.assertEqual(status, "skipped", message)
        self.assertTrue(message.startswith("not run: no origin remote"), message)

    def test_check_6_origin_compare_is_its_own_skip_line_with_an_upstream_only_repo(self):
        self.git("remote", "rename", "origin", "upstream")
        out = io.StringIO()
        ctx = dict(self.ctx(gh=["gh"]), repo_only=True)
        preflight.run_checks(ctx, out)
        six = [line for line in out.getvalue().splitlines() if re.match(r"(pass|skipped|fail) +6 ", line)]
        self.assertEqual(len(six), 2, out.getvalue())
        self.assertTrue(six[1].startswith("skipped") and "not run: no origin remote" in six[1], six)
        self.assertNotIn("not run", six[0])

    def test_with_gh_present_or_named_by_the_person_no_refusal_is_relaxed(self):
        status, message = self.status(preflight.check_repo, gh=["no-such-gh-program"])
        self.assertEqual((status, "not installed" in message), ("fail", True))
        self.git("remote", "remove", "origin")
        self.assertEqual(self.status(preflight.check_repo)[0], "fail")  # the stand-in gh is present: still fails
        self.git("remote", "remove", "origin", repo=self.specs)
        self.assertEqual(self.status(preflight.check_specs)[0], "fail")


if __name__ == "__main__":
    unittest.main()
