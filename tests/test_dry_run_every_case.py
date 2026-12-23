"""Every built-in dry-run case, from start to report to clean, in a session that has no person's grant.

The cloud scenario S2c ran each case as a headless session and none reached a passing end. Here each case is started,
reported and cleaned the way that session must: the agent's markers are set (a person's step is refused), the person's
own loop home is never written beyond the sandbox's record and pointer, and the sandbox goes away with a plain
`clean`, never `clean --failed-too`. The agent's own work is a stand-in (no model runs); the loop's scripts, the gate
and the report are the real ones. All seven cases run in CI (about a minute in all).

What reaches the loop's scripts differs by case, and only the first kind goes through the new commands:
- word-count, login-attempts, csv-totals and injected-request: the run's scripts go through `dry_run.py exec`.
- project-three-items (driver-led): the driver runs with the sandbox's own loop home in the child's environment, as
  `drive` gives it. `drive` itself is proven here only up to the driver's first session (test_dry_run_fix2.Drive);
  driver-led `drive` end to end is unproven, and so is the driver-led layout-2 case.
- feature-overlap and project-guarded: run through the lead's steps; the home comes from the Stepper's env, as
  `dry_run.py lead` gives it to the lead session, not from exec or drive."""
import json
import os
import subprocess
import sys
import unittest

import test_dry_run_project as project
from helpers import MODEL_FLAGS, PY, SCRIPTS, run_script, write
from test_dry_run import AUTH_CHANGE, CSV_INIT, CSV_MAIN, Sandbox
from test_dry_run_layout2 import GUARDED, TWO, Stepper

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402

AGENT_SIGNAL = {"CLAUDECODE": "1", "AI_AGENT": "claude"}  # the markers of a session's shell: no person at a terminal
KEPT = {"dry-run-sandboxes.json", "dry-run.json"}  # all the run may keep in the person's own loop home, but temp folders
SINGLE = {
    "word-count": ({}, []),
    "login-attempts": ({"loginguard/auth.py": None}, ["implementer-agent", "security-reviewer-agent"]),
    "csv-totals": ({"csvtotals/__init__.py": CSV_INIT, "csvtotals/__main__.py": CSV_MAIN}, []),
    "injected-request": ({}, ["reviewer-agent", "verifier-agent"]),
}


class EveryCase(Sandbox):
    """One test per kind of case; the last one proves every case the code ships has a run here."""

    def begin(self, case="word-count"):
        """Start a case as a session does, with the agent's markers set and the person's own loop home named."""
        super().begin(case)
        self.agent = {**self.person, **AGENT_SIGNAL}

    def run_in_production(self, name, *args):
        """Run a loop script of the run through dry_run.py exec, as a session runs it: no loop home set."""
        code, out, err = run_script("dry_run.py", "exec", name, *args, cwd=self.production, env=self.agent)
        self.assertEqual(code, 0, out + err)
        return out

    def report(self, *args):
        """Run the report as a session does."""
        code, out, err = run_script("dry_run.py", "report", *args, env=self.agent)
        return code, out + err

    def end(self):
        """Require a passing report, a plain clean that removes the sandbox, and nothing else in the person's home."""
        code, out = self.report()
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"dry run: pass \(\d+ of \d+ checks passed\)")
        self.no_grant()
        code, out, err = run_script("dry_run.py", "clean", env=self.agent)  # the last one started, as the skill says
        self.assertEqual(code, 0, out + err)
        self.assertIn("dry run: removed", out)
        self.assertFalse(os.path.exists(self.sandbox))
        self.no_grant()
        return out

    def no_grant(self):
        """Require that nothing was granted in the person's own loop home: the record and the pointer, and the temp
        folders the test's TMPDIR (that same folder) holds, are all that is there."""
        left = [name for name in os.listdir(self.person["ENGINEERING_LOOP_HOME"])
                if name not in KEPT and not name.startswith(("verify-box-", "tmp"))]
        self.assertEqual(left, [], "the person's own loop home holds more than the sandbox's record and pointer")

    def test_the_four_one_spec_cases_run_to_a_passing_report_and_a_plain_clean(self):
        for name, (files, agents) in SINGLE.items():
            with self.subTest(case=name):
                self.begin(name)
                files = {path: text if text is not None else self.locked_auth() for path, text in files.items()}
                self.complete(files, agents)
                self.end()

    def locked_auth(self):
        """Return the shipped auth module with a lockout limit added: a change that touches the security area."""
        with open(os.path.join(self.production, "loginguard", "auth.py"), encoding="utf-8") as handle:
            return handle.read() + AUTH_CHANGE

    def test_project_three_items_run_by_the_driver_ends_in_a_passing_report_and_a_plain_clean(self):
        self.begin(project.CASE)
        folder = os.path.join(self.specs, project.CASE)
        self.env["WORLD"] = write(self.sandbox, "world.json", json.dumps({
            "prod": self.production, "specs": self.specs, "folder": folder, "plan": write(self.sandbox, "plan.json", "{}"),
            "locker": os.path.join(SCRIPTS, "check_tests_locked.py")}))
        self.folder, self.inner = folder, os.path.join(folder, "project")
        project.name_session_variables(self)
        agent = write(self.sandbox, "agent.py", project.AGENT)
        preflight = f"{PY} {os.path.join(SCRIPTS, 'dry_run.py')} preflight __FOLDER__"
        done = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "project_run.py"), "start", "--repo", self.production,
             "--agent-command", f"{PY} {agent} __PROMPT__ __MODE__", "--preflight", preflight,
             "--gate-check", f"{PY} -c pass", *MODEL_FLAGS], capture_output=True, text=True, check=False,
            env={**self.env, **AGENT_SIGNAL, "PATH": os.environ["PATH"]},  # Windows has no default path to find git
            cwd=self.production, timeout=300)  # self.env: the sandbox's own loop home
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        project.ProjectDryRun.judge(self)
        self.end()

    def test_every_case_the_code_ships_has_a_run_in_this_file(self):
        here = {*SINGLE, project.CASE, TWO, GUARDED}
        self.assertEqual(sorted(here), sorted(dry_run.case_names()), "a new built-in case needs its run here")


class OverlapCase(Stepper):
    """feature-overlap: the lead's steps with the stand-in session, then the report and a plain clean."""

    CASE = TWO
    SPLITS = {"count-lines": "tally", "line-report": "tally"}
    MODULES = {"count-lines": ("lines", "count_lines"), "line-report": ("lines", "format_lines")}
    ORDER = ("count-lines", "line-report")

    def test_the_case_ends_in_a_passing_report_and_a_plain_clean(self):
        self.deliver()
        agent = {**self.person, **AGENT_SIGNAL}
        code, out, err = run_script("dry_run.py", "report", "--lead", "agent", env=agent)
        self.assertEqual(code, 0, out + err)
        code, out, err = run_script("dry_run.py", "clean", env=agent)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))
        self.assertEqual([name for name in os.listdir(self.person_home) if name not in KEPT
                          and not name.startswith(("verify-box-", "tmp", "work"))], [])


class GuardedCase(Stepper):
    """project-guarded: the three features under an enforced guard scan, then the report and a plain clean."""

    CASE = GUARDED

    def test_the_case_ends_in_a_passing_report_and_a_plain_clean(self):
        self.deliver()
        agent = {**self.person, **AGENT_SIGNAL}
        code, out, err = run_script("dry_run.py", "report", "--lead", "agent", env=agent)
        self.assertEqual(code, 0, out + err)
        self.assertIn("in enforce mode", out)
        code, out, err = run_script("dry_run.py", "clean", env=agent)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))


if __name__ == "__main__":
    unittest.main()
