"""DRYRUN-FIX (D-3 to D-7, D-10): repeat delivers a run and keeps a failed one; report survives a hung case command
and names no witness where no agent stage ran; a layout-1 start of a layout-2 case is refused; commands print quoted."""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from unittest import mock

from helpers import PY, SCRIPTS, run_script, write
from test_dry_run import Sandbox
from test_dry_run_repeat import MODELS, Repeat, run_main

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402

LEAD = '''import json, os, re, subprocess, sys

found = re.search(r"to pass to every project_step.py start: `([^`]*)`", sys.argv[1])
flags = found.group(1).split() if found else []
done = subprocess.run([sys.executable, os.environ["STEP"], "start", "--split", "tally", "--repo", os.getcwd(), *flags],
                      capture_output=True, text=True, check=False, cwd=os.getcwd(),
                      env={**os.environ, "PATH": os.environ["FAKEBIN"] + os.pathsep + os.environ["PATH"]})
open(os.environ["RESULT"], "w").write(json.dumps({"exit": done.returncode, "said": done.stdout + done.stderr,
                                                  "flags": flags}))
print(json.dumps({"session_id": "stand-in"}))
'''


class RepeatModels(Repeat):
    """D-3: a repeat run tells its lead the person's model answers, so project_step.py start does not refuse."""

    def lead(self, *more):
        """Run one repeat whose lead runs project_step.py start as the skill does; return (code, output, what it saw)."""
        result = os.path.join(self.holder, "result.json")
        fake = os.path.join(self.holder, "bin")  # the step needs the agent tool on the path; it starts no session here
        for name in ("claude", "claude.bat"):
            os.chmod(write(fake, name, "#!/bin/sh\nexit 0\n"), 0o755)
        self.env.update(STEP=os.path.join(SCRIPTS, "project_step.py"), RESULT=result, FAKEBIN=fake)
        agent = write(self.holder, "lead.py", LEAD)
        code, out, err, _ = self.repeat("--variants", "as-written", "--total-usd", "100", *more,
                                        command=f"{PY} {agent} __PROMPT__ __USD__", models=False)
        seen = None
        if os.path.exists(result):
            with open(result, encoding="utf-8") as handle:
                seen = json.load(handle)
        return code, out + err, seen

    def test_the_lead_of_a_run_starts_the_project_with_the_models_the_person_named(self):
        code, said, seen = self.lead(*MODELS)
        self.assertEqual(code, 0, said)
        self.assertEqual(seen["flags"], MODELS)
        self.assertEqual(seen["exit"], 0, seen["said"])
        self.assertNotIn("no model chosen", seen["said"])

    def test_a_repeat_with_no_model_answer_is_refused_before_any_run(self):
        code, said, seen = self.lead()
        self.assertEqual((code, seen), (2, None))
        self.assertIn("no model chosen for the explore, write, review, lead groups", said)
        self.assertFalse(os.path.exists(self.folder))

    def test_dry_shows_the_answers_in_each_leads_command_and_needs_none(self):
        code, out, err = run_main("repeat", "--dry", "--runs", "1", "--variants", "as-written", "--usd", "25", *MODELS,
                                  env=self.env)
        self.assertEqual(code, 0, err)
        prompt = shlex.split(re.search(r"(?m)^  lead session command: (.*)$", out).group(1))[2]
        self.assertIn("--model-explore model-a --model-write model-b --model-review model-c --model-lead model-a",
                      prompt)
        self.assertEqual(run_main("repeat", "--dry", "--runs", "1", "--usd", "25", env=self.env)[0], 0)

    def test_dry_quotes_every_folder_it_prints_so_a_pasted_line_runs_one_command(self):
        folder = os.path.join(self.holder, "my runs;id")  # D-10
        code, out, err = run_main("repeat", "--dry", "--dir", folder, "--runs", "1", "--variants", "as-written",
                                  "--usd", "25", env=self.env)
        self.assertEqual(code, 0, err)
        sandbox = os.path.join(os.path.realpath(folder), "run-01-as-written")
        for word in ("start", "lead"):
            line = re.search(rf"(?m)^  {word}: (.*)$", out).group(1)
            self.assertIn(sandbox, shlex.split(line), line)
            self.assertNotIn(sandbox + " ", line)
        self.assertIn(shlex.quote(sandbox), re.search(r"(?m)^  report: (.*)$", out).group(1))


class FailedRepeatRun(Repeat):
    """D-4: a repeat run whose checks fail is evidence: a plain clean keeps it, as it keeps a failed report's."""

    def clean(self, sandbox):
        """Run a plain clean as the person would; return (exit code, stderr)."""
        code, _, err = run_script("dry_run.py", "clean", sandbox, env=self.env)
        return code, err

    def test_a_run_that_failed_its_checks_is_kept_by_a_plain_clean(self):
        self.repeat("--runs", "1", "--variants", "as-written", "--total-usd", "100")
        sandbox = self.report()["runs"][0]["sandbox"]
        self.assertIn("of", self.report()["runs"][0]["passed"])
        code, err = self.clean(sandbox)
        self.assertEqual(code, 2, err)
        self.assertIn("--failed-too", err)
        self.assertTrue(os.path.isdir(sandbox))

    def test_a_run_that_stopped_before_its_checks_is_kept_too(self):
        with mock.patch.object(dry_run, "checks", side_effect=dry_run.Stop("no checks")):
            self.repeat("--runs", "1", "--variants", "as-written", "--total-usd", "100")
        sandbox = self.report()["runs"][0]["sandbox"]
        self.assertEqual(self.clean(sandbox)[0], 2)
        self.assertTrue(os.path.isdir(sandbox))

    def test_a_run_whose_checks_all_passed_is_cleaned_by_a_plain_clean(self):
        with mock.patch.object(dry_run, "checks", return_value=[("everything", True, "")]):
            self.repeat("--runs", "1", "--variants", "as-written", "--total-usd", "100")
        sandbox = self.report()["runs"][0]["sandbox"]
        self.assertEqual(self.clean(sandbox)[0], 0)
        self.assertFalse(os.path.exists(sandbox))


class HungCaseCommand(Sandbox):
    """D-5: a case command that never ends is a failed check, not a traceback, and the sandbox is then kept."""

    STEP = {"name": "hangs", "args": ["-c", "pass"], "exit": 0}

    def hang(self, real=subprocess.run):
        """Return a subprocess.run that times out for a command of the case and runs everything else."""
        def run(argv, *args, **kwargs):
            if list(argv[1:3]) == ["-c", "pass"]:
                raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
            return real(argv, *args, **kwargs)
        return run

    def test_a_command_that_times_out_is_a_failure_that_names_it(self):
        self.begin()
        with mock.patch.object(dry_run.subprocess, "run", self.hang()):
            wrong = dry_run.cli_run(self.production, self.STEP)
        self.assertIn("did not finish", wrong)

    def test_report_ends_with_its_verdict_and_the_failed_sandbox_is_kept(self):
        self.begin("csv-totals")
        self.git(self.production, "checkout", "-q", "-b", "loop/001-csv-totals")
        step = {"name": "hangs", "args": ["-m", "csvtotals", "a.csv"], "exit": 0, "files": {"a.csv": ""}}

        def hang(argv, *args, real=subprocess.run, **kwargs):
            if list(argv[1:3]) == ["-m", "csvtotals"]:
                raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
            return real(argv, *args, **kwargs)

        original = dry_run.marked_case(self.sandbox)
        case = {**original, "expect": {"cli": [step]}}
        with mock.patch.object(dry_run.subprocess, "run", hang), mock.patch.object(dry_run, "marked_case",
                                                                                    return_value=case):
            code, out, err = run_main("report", self.sandbox, env=self.person)
        self.assertEqual(code, 1, err)
        self.assertIn("fail  the command: hangs: ", out)
        self.assertIn("dry run: fail", out)
        self.assertEqual(run_script("dry_run.py", "clean", self.sandbox, env=self.person)[0], 2)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_command_that_finishes_is_judged_as_before(self):
        self.begin()
        ok = {"name": "ok", "args": ["-c", "print('hi')"], "exit": 0, "stdout": "hi\n"}
        self.assertEqual(dry_run.cli_run(self.production, ok), "")
        self.assertIn("exit status 0, expected 3", dry_run.cli_run(self.production, {**ok, "exit": 3}))


class LayoutOneOfALayoutTwoCase(Sandbox):
    """D-7: a case that has only a layout-2 form is refused on --layout 1, with a line and no sandbox."""

    def test_start_refuses_it_with_exit_2_and_builds_nothing(self):
        holder = tempfile.mkdtemp(prefix="dry-fix-")
        self.addCleanup(lambda: subprocess.run([sys.executable, "-c", "import shutil,sys; shutil.rmtree(sys.argv[1], True)",
                                                holder], check=False))
        sandbox = os.path.join(os.path.realpath(holder), "sb")
        for case in ("feature-overlap", "project-guarded"):
            code, _, err = run_script("dry_run.py", "start", "--dir", sandbox, "--case", case, "--layout", "1",
                                      env={"ENGINEERING_LOOP_HOME": holder})
            self.assertEqual(code, 2, err)
            self.assertIn(f"{case} has no layout-1 form", err)
            self.assertNotIn("Traceback", err)
            self.assertFalse(os.path.exists(sandbox))

    def test_the_layout_a_case_has_is_still_started(self):
        self.begin()
        for case, layout in (("word-count", 1), ("project-three-items", 2), ("feature-overlap", 2)):
            self.assertEqual(dry_run.case_layout(dry_run.load_case(case), layout), layout)
        self.assertEqual(dry_run.case_layout(dry_run.load_case("feature-overlap")), 2)
        self.assertEqual(dry_run.case_layout(dry_run.load_case("project-three-items")), 1)
