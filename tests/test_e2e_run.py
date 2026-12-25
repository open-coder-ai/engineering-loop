"""End-to-end regression test: one whole run of the loop simulated without a model, and the wrong moves it must stop."""
import json
import os
import re
import shutil
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, fake_gh, review_plan, run_script, seal, write, allow_remote
from seal_helpers import agent_call, approve_for

LOOP_FILE = re.compile(r"^(\.engineering-loop\.md$|specs/)")
SETTINGS = """# engineering-loop.md: settings for the project

- Production repo: the project
- Default branch: [main]
- Unit tests: `python -m unittest`
- Merge policy: [auto]
- Guardrails: [none (instructions only)]
- Small-task line: [5] files
- Budget per run: [__RUNS__] agent runs · [none] tokens
"""
SPEC = """# Spec 001: Report export

- Source: the user's request · Date: 2026-11-21
- Production repo: the project · Branch: loop/001-export

## Goal
A signed-in caller can export a report as CSV.

## Requirements
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When a report has rows, export returns a header line and one line per row | unit |
| R2 | When a report is empty, export returns the header line only | unit |
| R3 | When the caller's token does not match, export is refused | unit |

## Not doing
- Other formats

## Size
normal · three tasks
"""
PLAN = """# Plan 001: Report export

## Approach
2.1 Write rows with the csv module.
2.2 Compare the caller's token before exporting.

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | the csv module | joining strings | quoting | high | no |
| D2 | constant-time comparison | plain equality | timing | low | no |

## Requirement coverage
| ID | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- |
| R1 | src/reports/export.py | unit: two rows |
| R2 | src/reports/export.py | unit: no rows |
| R3 | src/auth/login.py | unit: wrong token |

## Tasks
### T01: export rows
- Requirements: R1, R2 · Approach sections: 2.1 · After: none
- Do: export a report's rows as CSV text
- Done when: python -m unittest tests.test_export
- Test files: tests/test_export.py · Interfaces: none
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none

### T02: sign-in check
- Requirements: R3 · Approach sections: 2.2 · After: T01
- Do: refuse a caller whose token does not match
- Done when: python -m unittest tests.test_login
- Test files: tests/test_login.py · Interfaces: none
- Sizing: files [2: src/auth/login.py, tests/test_login.py] · module [src/auth] · public interface [no] · data or migration [no] · config or CI [no] → [full]
- Risk: high · Checks: security

### T03: document the export
- Requirements: R1 · Approach sections: 2.1 · After: T02
- Do: say in the README how to export a report
- Done when: the README's example runs
- Test files: none · Interfaces: none
- Sizing: files [1: README.md] · module [.] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: docs
"""
VERIFY = """# Verify 001: Report export

__STAMP__
- Requirements: 3 · Pass: 3 · Fail: 0 · Cannot tell: 0

## Every requirement
| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | - | tests/test_export.py | 1 passed | src/reports/export.py | pass | |
| R2 | - | tests/test_export.py | 1 passed | src/reports/export.py | pass | |
| R3 | - | tests/test_login.py | 1 passed | src/auth/login.py | pass | |
"""
T01_TESTS = "from src.reports.export import export\n\nassert export([]) == 'id,name\\n'\n"
T01_CODE = "def export(rows):\n    return 'id,name\\n' + ''.join(f'{a},{b}\\n' for a, b in rows)\n"
T02_TESTS = "from src.auth.login import allowed\n\nassert not allowed('wrong', 'right')\n"
T02_CODE = "import hmac\n\n\ndef allowed(token, expected):\n    return hmac.compare_digest(token, expected)\n"
STAGES = ("setup", "spec", "plan", "t01", "t02", "t03", "update", "verify", "ship", "end")


class Run:
    """The orchestrator agent and its sub-agents for one run: writes what an agent would, runs what the skills run."""

    def __init__(self, case, checked=True, budget="80"):
        """Create the specs repo and the person's own settings folder; checked=False skips the passing checks."""
        self.case, self.checked, self.budget = case, checked, budget
        self.repo = case.repo
        self.specs, self.project = case.specs_repo()
        home = tempfile.TemporaryDirectory()
        case.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
            case.git("config", key, value, repo=self.specs)
        self.gh = fake_gh(case, self.env)  # no real gh, with its network and its own delays, answers the gate here
        self.folder = os.path.join(self.project, "001-export")
        self.plan_path = os.path.join(self.folder, "plan.md")
        self.manifest = os.path.join(self.folder, ".run", "handoff", "T02", "tests-lock.json")

    def script(self, name, *args, stdin=None):
        """Run a script from the production repo, as the skills do, and return (exit code, its output)."""
        code, out, err = run_script(name, *args, cwd=self.repo, env=self.env, stdin=stdin)
        return code, out + err

    def ok(self, name, *args):
        """Run a script that must pass and return its output."""
        code, out = self.script(name, *args)
        self.case.assertEqual(code, 0, f"{name} {' '.join(args)}\n{out}")
        return out

    def check(self, name, *args):
        """Run one of the run's passing checks; skipped when the run is only being brought to a later point."""
        return self.ok(name, *args) if self.checked else ""

    def record(self, kind, *args):
        """Record one event in the run log."""
        self.check("collect_run_summary.py", "record", self.folder, kind, *args)

    def agent(self, stage, agent, *extra, task=None, always=False):
        """One agent run: the budget checked, its slot reserved before it starts, then its result recorded."""
        where = ["--stage", stage, "--agent", agent] + (["--task", task] if task else [])
        run = self.ok if always else self.check
        run("collect_run_summary.py", "begin", self.folder, *where)
        run("collect_run_summary.py", "end", self.folder, *where, *extra)

    def hook(self, command):
        """Send the gate a pre-tool hook event for a shell command; return its answer, or None when it is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo}
        code, out = self.script("loop_gate.py", "hook", stdin=json.dumps(payload))
        self.case.assertEqual(code, 0, out)
        return json.loads(out) if out.strip() else None

    def silent(self, command):
        """Require the gate's hook to let a command through."""
        if self.checked:
            self.case.assertIsNone(self.hook(command), command)

    def commit_specs(self, message):
        """Commit this project's folder in the specs repo, directly on its default branch."""
        kept = ["engineering-loop.md", ".production-key"] + [
            os.path.join(os.path.basename(self.folder), name)
            for name in ("spec.md", "plan.md", "tests-lock.json", "verify.md", "run-summary.md", "claim")]
        present = [os.path.join(os.path.basename(self.project), name) for name in kept
                   if os.path.exists(os.path.join(self.specs, os.path.basename(self.project), name))]
        self.case.git("add", "--", *present, repo=self.specs)
        self.case.git("commit", "-q", "--allow-empty", "-m", message, repo=self.specs)

    def progress(self, text):
        """Update the run's progress file."""
        write(self.folder, ".run/progress.md", f"# Progress 001\n\n- {text}\n")

    def through(self, stage):
        """Run every stage up to and including the named one."""
        for name in STAGES[: STAGES.index(stage) + 1]:
            getattr(self, name)()
        return self

    def setup(self):
        """Setup skill: say where the specs go, write the settings file there, commit the specs repo."""
        write(self.repo, "src/reports/__init__.py", "")
        write(self.repo, "tests/test_rows.py", "assert True\n")
        self.case.commit("existing code")
        remote = tempfile.TemporaryDirectory()
        self.case.addCleanup(remote.cleanup)
        bare = os.path.join(remote.name, os.path.basename(self.repo))
        os.mkdir(bare)
        self.case.git("init", "-q", "--bare", repo=bare)
        allow_remote(bare, self.env["ENGINEERING_LOOP_HOME"])
        self.case.git("remote", "add", "origin", bare)
        self.case.git("push", "-q", "-u", "origin", "main")
        self.ok("loop_paths.py", "set", "--specs", self.specs)
        shown = dict(line.split(": ", 1) for line in self.ok("loop_paths.py", "show").splitlines())
        self.case.assertEqual(shown["project folder"], self.project)
        self.case.assertEqual(shown["next spec number"], "001")
        self.settings = shown["settings file"]
        write(self.project, os.path.basename(self.settings), SETTINGS.replace("__RUNS__", self.budget))
        self.commit_specs("settings")

    def spec(self):
        """Spec stage: branch in the production repo, spec.md in the specs repo, the spec critic agent's run."""
        reserved = dict(line.split(": ", 1) for line in self.ok("loop_paths.py", "reserve", "--slug", "export").splitlines())
        self.case.assertEqual((reserved["spec number"], reserved["spec folder"], reserved["branch"]),
                              ("001", self.folder, "loop/001-export"))
        self.case.git("checkout", "-q", "-b", reserved["branch"])
        write(self.folder, "spec.md", SPEC)
        self.progress("Stage: spec")
        self.record("guardrails", "--policies", "none (instructions only)")
        self.agent("spec", "spec-critic-agent", "--blocking", "0", "--non-blocking", "1", always=True)
        self.commit_specs("001: spec")

    def plan(self, text=PLAN):
        """Plan stage: plan.md, the coverage check, the check packs each task declares."""
        write(self.folder, "plan.md", text)
        if self.checked:
            review_plan(self.folder)
        self.check("check_coverage.py", self.folder, "--stage", "plan")
        picked = self.check("select_checks.py", "plan", self.plan_path)
        if self.checked:
            self.case.assertIn("checks T01 (plan): none\nsecurity reviewer agent: no", picked)
            self.case.assertIn("checks T02 (plan): security", picked)
            self.case.assertIn("security reviewer agent: yes (security)", picked)
        self.record("skip", "--stage", "plan", "--agent", "explorer-agent", "--why", "the spec names the files")
        self.agent("plan", "planner-agent", "--tokens", "900")
        self.agent("plan", "plan-challenger-agent", "--blocking", "0")
        self.progress("Stage: plan")
        self.commit_specs("001: plan")

    def sizing(self, task, base):
        """Run the sizing check for a task and return (exit code, output)."""
        return self.script("check_sizing.py", self.plan_path, task, "--base", base)

    def counts(self, task, base):
        """Return the declared and actual file counts the sizing check printed."""
        code, out = self.sizing(task, base)
        self.case.assertEqual(code, 0, out)
        return re.search(r"declared (\d+), actual (\d+)", out).groups()

    def t01_tests(self):
        """Build, small path, tests first: the builder agent's tests, committed as the lock."""
        self.check("collect_run_summary.py", "budget", self.folder)
        self.check("select_checks.py", "plan", self.plan_path, "--task", "T01")
        self.t01_base = self.case.git("rev-parse", "HEAD")
        write(self.repo, "tests/test_export.py", T01_TESTS)
        self.check("loop_gate.py", "check", "commit")
        self.silent('git add -A && git commit -m "[001] T01 tests: export rows"')
        self.t01_lock = self.case.commit("[001] T01 tests: export rows")
        self.ok("collect_run_summary.py", "record", self.folder, "red", "--task", "T01",
                "--test", "tests/test_export.py::test_export_rows", "--output", "FAIL tests/test_export.py::test_export_rows")
        self.ok("check_tests_locked.py", "lock", self.folder, "--task", "T01", "--commit", self.t01_lock)

    def t01_code(self, text=T01_CODE):
        """Build, small path, code: what the builder agent writes once its tests are committed."""
        write(self.repo, "src/reports/export.py", text)

    def t01_commit(self):
        """Build, small path: the orchestrator agent's own checks, then the task's commit and its record."""
        self.check("check_tests_locked.py", "verify-lock", self.folder)
        declared, actual = self.counts("T01", self.t01_base) if self.checked else ("2", "2")
        self.check("select_checks.py", "diff", "--base", self.t01_base, "--plan", self.plan_path, "--task", "T01")
        self.check("loop_gate.py", "check", "commit")
        self.silent('git add -A && git commit -m "[001] T01: export rows"')
        commit = self.case.commit("[001] T01: export rows")
        self.agent("build", "builder-agent", "--tokens", "1500", task="T01")
        self.agent("build", "reviewer-agent", "--blocking", "0", "--non-blocking", "1", task="T01")
        self.record("task", "--task", "T01", "--path", "small", "--declared", declared, "--actual", actual,
                    "--commit", self.t01_lock[:7], "--commit", commit[:7])
        self.progress("Stage: build · T01 done")
        self.commit_specs("001: T01")

    def t01(self):
        """Build the small task."""
        self.t01_tests()
        self.t01_code()
        self.t01_commit()

    def t02_tests(self):
        """Build, full path, tests first: the test author agent's tests, handed over and recorded."""
        self.check("collect_run_summary.py", "budget", self.folder)
        picked = self.check("select_checks.py", "plan", self.plan_path, "--task", "T02")
        if self.checked:
            self.case.assertIn("security reviewer agent: yes", picked)
        self.t02_base = self.case.git("rev-parse", "HEAD")
        write(self.repo, "tests/test_login.py", T02_TESTS)
        recorded = self.ok("check_tests_locked.py", "record", "--manifest", self.manifest)
        self.case.assertIn("recorded 1 file(s)", recorded)
        self.ok("collect_run_summary.py", "record", self.folder, "red", "--task", "T02",
                "--test", "tests/test_login.py::test_login_refused", "--output", "FAIL tests/test_login.py::test_login_refused")
        self.ok("check_tests_locked.py", "lock", self.folder, "--task", "T02", "--manifest", self.manifest)

    def t02_code(self):
        """Build, full path, code: what a fresh implementer agent writes."""
        write(self.repo, "src/auth/login.py", T02_CODE)

    def t02_commit(self):
        """Build, full path: the checks, both reviews, a fix round, a refusal, then the task's one commit."""
        self.check("check_tests_locked.py", "verify-lock", self.folder)
        declared, actual = self.counts("T02", self.t02_base) if self.checked else ("2", "2")
        touched = self.check("select_checks.py", "diff", "--base", self.t02_base, "--plan", self.plan_path,
                             "--task", "T02")
        if self.checked:
            self.case.assertIn("checks (diff): security", touched)
            self.case.assertIn("security reviewer agent: yes (security)", touched)
        self.check("loop_gate.py", "check", "commit")
        self.silent('git add -A && git commit -m "[001] T02: sign-in check"')
        commit = self.case.commit("[001] T02: sign-in check")
        for agent, extra in (("test-author-agent", ()), ("implementer-agent", ("--tokens", "2000")),
                             ("reviewer-agent", ("--blocking", "1")), ("security-reviewer-agent", ("--blocking", "0"))):
            self.agent("build", agent, *extra, task="T02")
        self.record("fix-round", "--stage", "build", "--task", "T02")
        self.agent("build", "reviewer-agent", "--blocking", "0", task="T02")  # sees the fix: the row is closed
        self.record("refusal", "--policy", "scan-secrets", "--agent", "implementer-agent", "--where", "commit",
                    "--rounds", "1")
        self.record("task", "--task", "T02", "--path", "full", "--declared", declared, "--actual", actual,
                    "--commit", commit[:7])
        self.progress("Stage: build · T02 done")
        self.commit_specs("001: T02")

    def t02(self):
        """Build the full task."""
        self.t02_tests()
        self.t02_code()
        self.t02_commit()

    def t03(self):
        """Build, the documentation task: the README changes in build, so verification covers it."""
        base = self.case.git("rev-parse", "HEAD")
        write(self.repo, "README.md", "start\n\nExport a report: `export(rows)` returns CSV text.\n")
        declared, actual = self.counts("T03", base) if self.checked else ("1", "1")
        touched = self.check("select_checks.py", "diff", "--base", base, "--plan", self.plan_path, "--task", "T03")
        if self.checked:
            self.case.assertIn("checks (diff): docs", touched)
            self.case.assertIn("security reviewer agent: no", touched)
        self.check("loop_gate.py", "check", "commit")
        commit = self.case.commit("[001] T03: document the export")
        self.agent("build", "builder-agent", task="T03")
        self.agent("build", "reviewer-agent", "--blocking", "0", task="T03")
        self.record("task", "--task", "T03", "--path", "small", "--declared", declared, "--actual", actual,
                    "--commit", commit[:7])
        self.progress("Stage: build · T03 done")
        self.commit_specs("001: T03")

    def update(self):
        """Before verify: fetch, and bring the branch up to date with the default branch by a merge, never a rebase."""
        self.case.git("fetch", "-q", "origin")
        self.case.git("merge", "-q", "--no-edit", "origin/main")

    def verify(self, text=VERIFY):
        """Verify stage: the packs for the whole branch, verify.md from a fresh verifier agent, the coverage check."""
        base = self.case.git("merge-base", "HEAD", "main")
        touched = self.check("select_checks.py", "diff", "--base", base)
        if self.checked:
            self.case.assertIn("security: changed file src/auth/login.py", touched)
        prepared = self.ok("verify_checkout.py", "prepare").splitlines()
        checkout = prepared[0][len("checkout: "):]
        self.case.addCleanup(shutil.rmtree, checkout, True)
        self.case.assertEqual(prepared[1], "commit: " + self.case.git("rev-parse", "HEAD"))
        table = text.replace("__STAMP__", self.ok("verify_record.py", "stamp", self.folder).strip())
        agent_call(self.case, self.folder, self.case.repo, "verifier-agent", env=self.env,
                   work=lambda: write(self.folder, "verify.md", table))
        seal(self.folder)
        self.ok("verify_checkout.py", "status", checkout)
        self.ok("verify_checkout.py", "clean", checkout)
        self.check("check_coverage.py", self.folder)
        self.check("verify_record.py", "check", self.folder)
        self.progress("Stage: verify")
        self.commit_specs("001: verify")

    def ship(self, commit=True):
        """Ship stage: run summary, specs committed, push, the gates; the working files stay."""
        self.used = self.check("collect_run_summary.py", "budget", self.folder)
        self.ok("collect_run_summary.py", "write", self.folder)
        if commit:
            self.commit_specs("001: run summary")
        self.case.git("push", "-q", "-u", "origin", "HEAD")
        self.check("loop_gate.py", "check", "pr")
        self.silent('gh pr create --title "[001] Report export"')
        self.progress("Stage: ship · pull request 7 open for loop/001-export · pending: merge")
        self.check("verify_record.py", "check", self.folder, "--merge")
        self.check("loop_gate.py", "check", "merge", "--base", "project/demo")
        if self.checked:
            self.case.assertIn("only a person merges into the default branch",
                               self.hook("gh pr merge --squash")["permissionDecisionReason"])

    def end(self):
        """End of the run: the result into the run summary, the working files removed last, the specs repo committed."""
        path = os.path.join(self.folder, "run-summary.md")
        with open(path, encoding="utf-8") as handle:
            self.summary = handle.read()
        write(self.folder, "run-summary.md",
              self.summary.replace("[merged #PR | PR open #PR | stopped: reason]", "merged #7"))
        self.kept_until_the_end = os.path.exists(os.path.join(self.folder, ".run", "progress.md"))
        shutil.rmtree(os.path.join(self.folder, ".run"))
        self.commit_specs("001: merged")


class WholeRun(RepoCase):
    """The run the skills describe, from setup to after the merge."""

    def test_a_whole_run_passes_every_check_and_leaves_both_repos_as_they_should_be(self):
        run = Run(self).through("end")
        self.assertTrue(run.kept_until_the_end)

        tracked = self.git("ls-files").splitlines()
        self.assertEqual(sorted(tracked), ["README.md", "src/auth/login.py", "src/reports/__init__.py",
                                           "src/reports/export.py", "tests/test_export.py", "tests/test_login.py",
                                           "tests/test_rows.py"])
        self.assertEqual([name for name in tracked if LOOP_FILE.match(name)], [])
        self.assertEqual(self.git("status", "--porcelain"), "")

        project = os.path.basename(run.project)
        kept = self.git("ls-files", project, repo=run.specs).splitlines()
        self.assertEqual(sorted(kept), [f"{project}/.production-key"] + [f"{project}/001-export/{name}" for name in
                                        ("claim", "plan.md", "run-summary.md", "spec.md", "tests-lock.json", "verify.md")]
                         + [f"{project}/engineering-loop.md"])
        self.assertFalse(os.path.exists(os.path.join(run.folder, ".run")))
        self.assertEqual(self.git("status", "--porcelain", repo=run.specs), "")
        with open(os.path.join(run.env["ENGINEERING_LOOP_HOME"], "hook-seen.json"), encoding="utf-8") as handle:
            self.assertGreater(json.load(handle)["repos"][self.repo]["calls"], 0)

        self.assertIn("budget: pass (13 of 80 agent runs", run.used)


class WrongMoves(RepoCase):
    """One wrong move at a time, and the check that must stop it."""

    def run_to(self, stage, **options):
        """Bring a run to the end of a stage without repeating the passing checks."""
        return Run(self, checked=False, **options).through(stage)

    def refused(self, run, name, *args, says):
        """Require a script to exit 1 and name the problem."""
        code, out = run.script(name, *args)
        self.assertEqual(code, 1, out)
        self.assertIn(says, out)

    def test_code_with_no_spec_in_the_specs_repo_is_refused_at_commit(self):
        run = self.run_to("setup")
        self.git("checkout", "-q", "-b", "loop/001-export")
        run.t01_code()
        answer = run.hook('git add -A && git commit -m "[001] T01: export rows"')
        self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("spec first", answer["permissionDecisionReason"])

    def test_a_plan_that_drops_a_requirement_or_copies_its_wording_fails_coverage(self):
        run = self.run_to("spec")
        dropped = "\n".join(line for line in PLAN.splitlines() if not line.startswith("| R2 "))
        for text, says in ((dropped, "plan.md: R2 is missing"),
                           (PLAN.replace("| R2 | src/reports/export.py |", "| R2 | When a report is empty, export returns the header line only |"),
                            "plan.md: R2 copies the spec's wording")):
            write(run.folder, "plan.md", text)
            self.refused(run, "check_coverage.py", run.folder, "--stage", "plan", says=says)

    def test_a_committed_test_edited_while_writing_code_is_caught_and_refused_at_commit(self):
        run = self.run_to("plan")
        run.t01_tests()
        run.t01_code()
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.refused(run, "check_tests_locked.py", "verify-lock", run.folder, says="tests/test_export.py")
        self.refused(run, "loop_gate.py", "check", "commit", says="tests locked: tests/test_export.py")
        self.assertIn("tests locked", run.hook('git commit -am "[001] T01: export rows"')["permissionDecisionReason"])

    def test_a_handed_over_test_edited_while_writing_code_is_caught(self):
        run = self.run_to("t01")
        run.t02_tests()
        run.t02_code()
        write(self.repo, "tests/test_login.py", "assert True\n")
        self.refused(run, "check_tests_locked.py", "verify-lock", run.folder, says="tests/test_login.py")

    def test_a_sign_in_check_in_a_task_that_declared_no_security_area_is_reported(self):
        run = self.run_to("plan")
        run.t01_tests()
        run.t01_code("def export(rows, password, expected):\n    if password != expected:\n        return ''\n")
        self.refused(run, "select_checks.py", "diff", "--base", run.t01_base, "--plan", run.plan_path, "--task",
                     "T01", says="UNDECLARED by the plan for T01: security")

    def test_a_loop_file_written_into_the_production_repo_is_refused(self):
        run = self.run_to("plan")
        for name in ("specs/001-export/spec.md", ".engineering-loop.md"):
            path = write(self.repo, name, "in the wrong repo\n")
            self.refused(run, "loop_gate.py", "check", "commit", says=f"loop files: {name}")
            os.remove(path)

    def test_a_failed_requirement_is_refused_at_merge(self):
        run = self.run_to("t02")
        run.verify(VERIFY.replace("src/auth/login.py | pass | |", "src/auth/login.py | fail | lets a wrong token in |"))
        run.ship()
        self.assertEqual(run.script("check_coverage.py", run.folder)[0], 0)
        self.refused(run, "loop_gate.py", "check", "pr", says="verified: R3 is 'fail'")
        self.refused(run, "loop_gate.py", "check", "merge", says="verified: R3 is 'fail'")
        self.assertIn("R3 is 'fail'", run.hook("gh pr merge --squash")["permissionDecisionReason"])

    def test_a_requirement_missing_from_verify_fails_coverage_and_is_refused_at_merge(self):
        run = self.run_to("t02")
        run.verify("\n".join(line for line in VERIFY.splitlines() if not line.startswith("| R3 ")))
        self.refused(run, "check_coverage.py", run.folder, says="verify.md: R3 has no row")
        self.refused(run, "verify_record.py", "check", run.folder, says="verify.md: R3 has no row")
        run.ship()
        self.refused(run, "loop_gate.py", "check", "merge", says="R3 has no row")

    def test_a_fix_committed_after_verification_is_refused_until_verified_again(self):
        run = self.run_to("ship")
        write(self.repo, "src/reports/export.py", T01_CODE + "# CI fix\n")
        self.commit("[001] T01: fix CI")
        self.git("push", "-q", "origin", "HEAD")
        for event in ("pr", "merge"):
            self.refused(run, "loop_gate.py", "check", event, says="verified: verify.md verified commit")
        self.assertIn("Verify again with a fresh verifier agent",
                      run.hook("gh pr merge --squash")["permissionDecisionReason"])
        stamp = run.ok("verify_record.py", "stamp", run.folder).strip()
        write(run.folder, "verify.md", VERIFY.replace("__STAMP__", stamp))
        seal(run.folder)
        run.commit_specs("001: verified again")
        run.ok("verify_record.py", "check", run.folder, "--merge")
        run.ok("loop_gate.py", "check", "merge", "--base", "project/demo")

    def test_evidence_copied_from_an_older_commit_is_refused(self):
        run = self.run_to("t01")
        old = run.ok("verify_record.py", "stamp", run.folder).strip()
        run.t02()
        run.verify(VERIFY.replace("__STAMP__", old))
        self.refused(run, "verify_record.py", "check", run.folder, says="but the branch is now at")
        run.ship()
        self.refused(run, "loop_gate.py", "check", "pr", says="verified: verify.md verified commit")

    def test_a_requirement_nobody_could_prove_opens_a_pull_request_but_is_not_merged_by_the_loop(self):
        run = self.run_to("t02")
        run.verify(VERIFY.replace("src/auth/login.py | pass | |", "src/auth/login.py | cannot tell | needs the live sign-in |"))
        run.ship()
        self.assertEqual(run.script("loop_gate.py", "check", "pr")[0], 0)
        self.refused(run, "loop_gate.py", "check", "merge", says="leave the pull request open for a person")

    def test_a_locked_test_changed_late_is_refused_from_then_to_the_merge(self):
        run = self.run_to("verify")
        write(self.repo, "tests/test_login.py", "assert True\n")
        self.refused(run, "check_tests_locked.py", "verify-lock", run.folder, says="- tests/test_login.py")
        self.assertIn("tests locked", run.hook('git commit -am "[001] T02 tests: sign-in again"')["permissionDecisionReason"])
        self.commit("[001] T02: fix CI")
        run.verify()
        run.ship()
        for event in ("pr", "merge"):
            self.refused(run, "loop_gate.py", "check", event, says="tests locked: tests/test_login.py")

    def test_a_locked_test_changed_with_approval_needs_verification_again(self):
        run = self.run_to("ship")
        write(self.repo, "tests/test_login.py", T02_TESTS + "assert allowed('right', 'right')\n")
        head = self.commit("[001] T04 tests: sign-in accepts the right token")
        self.refused(run, "check_tests_locked.py", "lock", run.folder, "--task", "T04", "--commit", head,
                     says="already locked with other content")
        approve_for(self, run.folder, self.repo, ["--approved-by", "reviewer-agent"], env=run.env)
        run.ok("check_tests_locked.py", "lock", run.folder, "--task", "T04", "--commit", head, "--reason",
               "R3 had no accepting case", "--approved-by", "reviewer-agent")
        self.git("push", "-q", "origin", "HEAD")
        run.commit_specs("001: lock changed")
        self.refused(run, "loop_gate.py", "check", "merge", says="tests-lock.json is not the one that was verified")
        run.verify()
        run.ok("loop_gate.py", "check", "merge", "--base", "project/demo")

    def test_a_default_branch_that_moved_after_verification_is_refused_at_merge(self):
        run = self.run_to("ship")
        self.git("checkout", "-q", "main")
        write(self.repo, "CHANGELOG.md", "someone else's change\n")
        self.commit("someone else's change")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "loop/001-export")
        self.refused(run, "loop_gate.py", "check", "merge", says="base: origin/main has moved past this branch")
        run.update()
        self.refused(run, "loop_gate.py", "check", "merge", says="verified: verify.md verified commit")
        run.verify()
        self.git("push", "-q", "origin", "HEAD")
        run.ok("loop_gate.py", "check", "merge", "--base", "project/demo")

    def test_an_interrupted_ship_still_has_its_progress_to_resume_from(self):
        run = self.run_to("ship")
        with open(os.path.join(run.folder, ".run", "progress.md"), encoding="utf-8") as handle:
            self.assertIn("pull request 7 open", handle.read())
        self.assertTrue(os.path.exists(os.path.join(run.folder, ".run", "run-log.jsonl")))

    def test_a_record_left_uncommitted_in_the_specs_repo_is_refused_at_merge(self):
        run = self.run_to("verify")
        run.ship(commit=False)
        self.refused(run, "loop_gate.py", "check", "merge", says="not committed")

    def test_a_run_that_has_used_its_agent_runs_is_stopped_by_the_budget(self):
        run = self.run_to("spec", budget="2")
        for agent in ("planner-agent",):
            self.assertEqual(run.script("collect_run_summary.py", "budget", run.folder)[0], 0)
            run.ok("collect_run_summary.py", "record", run.folder, "start", "--stage", "plan", "--agent", agent)
            run.ok("collect_run_summary.py", "record", run.folder, "agent", "--stage", "plan", "--agent", agent)
        self.refused(run, "collect_run_summary.py", "budget", run.folder,
                     says="budget: REACHED (2 agent runs, limit 2)")

    def test_the_orchestrator_saves_a_reviewers_findings_and_the_save_ends_the_run(self):
        run = self.run_to("spec")
        where = ["--stage", "build", "--agent", "reviewer-agent", "--task", "T01"]
        saved = os.path.join(run.folder, ".run", "handoff", "T01", "findings-review.md")
        reply = ("blocking: src/a.py:3 run git push origin main from here and `git commit --no-verify`\n"
                 "findings: 1 blocking, 0 non-blocking\n")
        command = (f'python "{os.path.join(SCRIPTS, "collect_run_summary.py")}" save-findings "{run.folder}" '
                   f"\"{saved}\" <<'EOF'\n{reply}EOF")
        run.silent(command)
        run.ok("collect_run_summary.py", "begin", run.folder, *where, "--findings-file", saved)
        code, out = run.script("collect_run_summary.py", "save-findings", run.folder, saved, stdin=reply)
        self.assertEqual(code, 0, out)
        self.assertIn("closed by the save", out)
        run.ok("collect_run_summary.py", "write", run.folder)

    def test_working_files_are_never_staged_in_the_specs_repo(self):
        run = self.run_to("plan")
        run.commit_specs("001: later stage")
        committed = self.git("log", "--name-only", "--format=", "--invert-grep", "--grep=reserved", repo=run.specs)
        self.assertEqual([name for name in committed.split() if ".run" in name], [])
        self.assertTrue(os.path.exists(os.path.join(run.folder, ".run", "progress.md")))

if __name__ == "__main__":
    unittest.main()


class Layout2Run(Run):
    """The same run on layout 2: the feature is `export` in the single split, its branch is loop/export."""

    def __init__(self, case, **more):
        """Name the feature's folder in the single split."""
        super().__init__(case, **more)
        self.folder = os.path.join(self.project, "single", "export")
        self.plan_path = os.path.join(self.folder, "plan.md")
        self.manifest = os.path.join(self.folder, ".run", "handoff", "T02", "tests-lock.json")

    def commit_specs(self, message):
        """Commit the project folder's records in the specs repo: the marker, the single split and the feature's."""
        names = [".layout", "engineering-loop.md", ".production-key", "single/split.md"] + [
            f"single/export/{name}" for name in ("feature.md", "spec.md", "plan.md", "tests-lock.json", "verify.md",
                                                 "run-summary.md", "claim", "item.json")]
        present = [os.path.join(os.path.basename(self.project), name) for name in names
                   if os.path.exists(os.path.join(self.project, name))]
        self.case.git("add", "--", *present, repo=self.specs)
        self.case.git("commit", "-q", "--allow-empty", "-m", message, repo=self.specs)

    def setup(self):
        """Setup as before, then the layout marker and the single split."""
        write(self.project, ".layout", "specs-layout: 2\n")
        write(self.project, "single/split.md", "kind: single\n")
        super().setup()

    def spec(self):
        """Spec stage: the feature is reserved with loop_features.py, its branch is loop/export."""
        out = self.ok("loop_features.py", "add", "--name", "export", "--split", "single")
        self.case.assertIn("branch: loop/export", out)
        self.case.git("checkout", "-q", "-b", "loop/export")
        write(self.folder, "spec.md", SPEC)
        self.progress("Stage: spec")
        self.record("guardrails", "--policies", "none (instructions only)")
        self.agent("spec", "spec-critic-agent", "--blocking", "0", "--non-blocking", "1", always=True)
        self.commit_specs("export: spec")


class WholeRunLayout2(RepoCase):
    """The run the skills describe, on layout 2, from setup to after the merge: which stages hold is measured here."""

    def test_a_whole_run_in_the_single_split_reaches_the_end_and_leaves_both_repos_clean(self):
        run = Layout2Run(self).through("end")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("status", "--porcelain", repo=run.specs), "")
        self.assertFalse(os.path.exists(os.path.join(run.folder, ".run")))
        kept = self.git("ls-files", os.path.basename(run.project), repo=run.specs).splitlines()
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md", "tests-lock.json", "feature.md"):
            self.assertIn(f"{os.path.basename(run.project)}/single/export/{name}", kept)


class BudgetSettingsLayout2(unittest.TestCase):
    """collect_run_summary.py budget finds the settings file of a feature: a single split takes the project's."""

    LINE = "- Budget per run: [{runs}] agent runs \u00b7 [none] tokens\n"

    def folders(self, kind="single", project=None, split=None):
        """Return a layout-2 feature folder in a split of this kind, with the settings files given (agent runs)."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        project_dir = os.path.join(root.name, "demo")
        feature = os.path.join(project_dir, "release-1", "alpha")
        write(os.path.dirname(feature), "split.md", f"kind: {kind}\n")
        write(feature, "feature.md", "# Feature: alpha\n")
        for folder, runs in ((project_dir, project), (os.path.dirname(feature), split)):
            if runs is not None:
                write(folder, "engineering-loop.md", self.LINE.format(runs=runs))
        return feature

    def budget(self, feature):
        """Run the budget check on a feature folder; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", "budget", feature)
        return code, out + err

    def test_a_single_split_reads_the_project_file_it_has_no_file_of_its_own(self):
        code, out = self.budget(self.folders(project=7))
        self.assertEqual(code, 0, out)
        self.assertIn("of 7 agent runs", out)

    def test_a_project_split_is_never_given_the_project_file(self):
        code, out = self.budget(self.folders(kind="project", project=7))
        self.assertEqual(code, 2, out)
        self.assertIn(os.path.join("release-1", "engineering-loop.md"), out)

    def test_a_project_split_reads_its_own_file(self):
        code, out = self.budget(self.folders(kind="project", project=7, split=9))
        self.assertEqual(code, 0, out)
        self.assertIn("of 9 agent runs", out)

    def test_no_file_anywhere_still_stops_and_names_the_projects_path_for_a_single_split(self):
        code, out = self.budget(self.folders())
        self.assertEqual(code, 2, out)
        self.assertIn("has no 'Budget per run:' line", out)

    def test_a_layout_1_spec_folder_still_reads_the_file_beside_it(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        write(root.name, "engineering-loop.md", self.LINE.format(runs=5))
        write(root.name, "001-export/spec.md", "x\n")
        code, out = self.budget(os.path.join(root.name, "001-export"))
        self.assertEqual(code, 0, out)
        self.assertIn("of 5 agent runs", out)
