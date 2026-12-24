"""DRYRUN-FIX-2: a built-in dry run needs no person's grant, because it is the loop's own sandbox.

The measured blockers of the cloud scenario (a session cannot set ENGINEERING_LOOP_HOME, project_run.py cannot take the
skill's own --preflight value, a failed or unused sandbox is kept, a catch-up merge fails the report) and the review
findings (a failed report overwritten by a pass, the lead's ids read from the sandbox, a split's stage lines missed,
the notes cut), each with the case that reproduced it and the correct case that must still pass."""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, exe_stand_in, run_script, stand_in, write
from test_dry_run import Sandbox
from test_dry_run_layout2 import AGENT, TWO, Stepper, load

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import dry_run_exec  # noqa: E402
import gate_unread  # noqa: E402
import loop_gate  # noqa: E402

AGENT_SIGNAL = {"CLAUDECODE": "1", "AI_AGENT": "claude"}  # what a session's shell has: no person at a terminal
MODELS = ("--model-explore", "m1", "--model-write", "m2", "--model-review", "m3", "--model-lead", "m4")


class Exec(Sandbox):
    """dry_run.py exec and drive: the sandbox's home for a script, with no variable in the command."""

    def setUp(self):
        """Start the plain case with the person's own loop home, as an agent session has it."""
        self.begin()
        self.agent = {**self.person, **AGENT_SIGNAL}

    def run_exec(self, *words, cwd=None, env=None):
        """Run dry_run.py exec as the person's session does (its own loop home), return (code, output)."""
        code, out, err = run_script("dry_run.py", "exec", *words, cwd=cwd or self.production, env=env or self.agent)
        return code, out + err

    def test_without_exec_a_loop_script_finds_no_specs_repo_for_the_sandbox(self):
        code, out, err = run_script("loop_paths.py", "show", cwd=self.production, env=self.agent)
        self.assertNotEqual(code, 0)
        self.assertIn("no specs repo is set", out + err)  # the case cloud S2c stopped on (B1)

    def test_exec_gives_the_script_the_sandboxs_own_loop_home(self):
        code, out = self.run_exec("loop_paths.py", "show")
        self.assertEqual(code, 0, out)
        self.assertIn(self.specs, out)

    def test_exec_drops_git_variables_from_the_childs_environment(self):
        self.assertEqual(dry_run_exec.child_env(self.sandbox).get("GIT_DIR"), None)
        with mock.patch.dict(os.environ, {"GIT_DIR": "/elsewhere", "GIT_WORK_TREE": "/x", "GIT_CONFIG_COUNT": "1",
                                          "KEEP_ME": "yes"}):
            env = dry_run_exec.child_env(self.sandbox)
        self.assertEqual([name for name in env if name.startswith("GIT_")], [])
        self.assertEqual(env["KEEP_ME"], "yes")  # the correct case: the rest of the environment stays
        self.assertEqual(env["ENGINEERING_LOOP_HOME"], os.path.join(self.sandbox, "loop-home"))

    def test_exec_acts_on_the_sandbox_the_current_folder_is_in_not_the_last_one_started(self):
        other = os.path.join(os.path.dirname(self.sandbox), "other")
        self.assertEqual(run_script("dry_run.py", "start", "--dir", other, *MODELS, env=self.person)[0], 0)
        code, out = self.run_exec("loop_paths.py", "show")
        self.assertEqual(code, 0, out)
        self.assertIn(self.specs, out)
        self.assertNotIn(os.path.join(other, "specs"), out)

    def test_exec_names_a_sandbox_with_dir_and_passes_the_scripts_exit_status_and_words(self):
        code, out = self.run_exec("--dir", self.sandbox, "loop_paths.py", "reserve", "--slug", "top-words")
        self.assertEqual(code, 0, out)
        self.assertIn("spec folder: ", out)
        code, out = self.run_exec("loop_paths.py", "nope")
        self.assertEqual(code, 2, out)

    def test_exec_refuses_a_folder_that_only_looks_like_a_sandbox(self):
        fake = os.path.join(os.path.dirname(self.sandbox), "fake")
        os.makedirs(os.path.join(fake, "loop-home"))
        write(fake, ".engineering-loop-dry-run", json.dumps({"case": "word-count", "token": "forged"}))
        code, out = self.run_exec("--dir", fake, "loop_paths.py", "show")
        self.assertEqual(code, 2, out)
        self.assertIn("is not a sandbox this machine's dry_run.py started", out)

    def test_exec_refuses_a_sandbox_whose_marker_token_is_not_the_one_in_the_persons_record(self):
        marker = os.path.join(self.sandbox, ".engineering-loop-dry-run")
        write(self.sandbox, ".engineering-loop-dry-run", json.dumps({"case": "word-count", "token": "another"}))
        self.assertTrue(os.path.exists(marker))
        code, out = self.run_exec("loop_paths.py", "show")
        self.assertEqual(code, 2, out)
        self.assertIn("is not a sandbox this machine's dry_run.py started", out)

    def test_exec_refuses_a_sandbox_whose_loop_home_is_a_link(self):
        home = os.path.join(self.sandbox, "loop-home")
        moved = home + "-real"
        os.rename(home, moved)
        os.symlink(moved, home)
        code, out = self.run_exec("loop_paths.py", "show")
        self.assertEqual(code, 2, out)
        self.assertIn("is not the sandbox's own loop home", out)

    def test_exec_runs_only_a_script_of_the_plugin_by_its_file_name(self):
        for name in ("../scripts/loop_paths.py", os.path.join(SCRIPTS, "loop_paths.py"), "dry_run.py", "dry_run_exec.py",
                     "nothing.py", "loop_paths", "README.md"):
            with self.subTest(script=name):
                code, out = self.run_exec(name, "show")
                self.assertEqual(code, 2, out)
                self.assertIn("is not a script of the plugin that exec runs", out)

    def test_exec_is_refused_in_a_loop_item_session(self):
        code, out = self.run_exec("loop_paths.py", "show", env={**self.agent, gate_unread.ITEM_SESSION: "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("refused in a loop item session", out)

    def test_exec_never_runs_a_persons_step_whatever_grant_sits_in_the_sandbox(self):
        real = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, real, True)
        project = os.path.join(real, "specs", "proj", "project")
        os.makedirs(project)
        grants = os.path.join(self.sandbox, "loop-home", "person-step-grants")
        os.makedirs(grants)
        write(grants, "forged.json", json.dumps({"forged": True}))  # a grant a session wrote into the sandbox's home
        steps = (("check_backlog.py", "approve", project, "--by", "agent"), ("loop_gate.py", "accept-config"),
                 ("project_run.py", "accept", "--repo", self.production), ("project_step.py", "reopen"),
                 ("project_step.py", "resume", "--lift-stop"), ("loop_features.py", "ship"),
                 ("close_review.py", "accept-finding"), ("onboard.py", "doctor", "--fix"),
                 ("specs_remote.py", "add"), ("folder_backend.py", "snapshot"), ("preflight_accept.py", "accept-check"))
        for words in steps:
            for cwd in (self.production, real):  # from the sandbox, and from a folder outside it
                with self.subTest(step=words[:2], cwd=os.path.basename(cwd)):
                    code, out = self.run_exec("--dir", self.sandbox, *words, cwd=cwd)
                    self.assertEqual(code, 2, out)
                    self.assertTrue("is a person's step" in out or "outside the sandbox" in out, out)
        self.assertFalse(os.path.exists(os.path.join(project, "approval.json")))

    def test_exec_refuses_a_folder_outside_the_sandbox_to_run_in_and_a_path_into_a_real_project(self):
        real = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, real, True)
        code, out = self.run_exec("--dir", self.sandbox, "loop_paths.py", "show", cwd=real)
        self.assertEqual(code, 2, out)
        self.assertIn("exec runs only in the sandbox", out)
        for word in (real, os.path.join(real, "specs"), f"--specs={real}", "../../..", "~"):
            with self.subTest(word=word):
                code, out = self.run_exec("loop_paths.py", "set", "--specs", word)
                self.assertEqual(code, 2, out)
                self.assertIn("outside the sandbox", out)
        link = os.path.join(self.production, "to-real")
        os.symlink(real, link)  # a link in the sandbox to a folder outside it is outside
        code, out = self.run_exec("loop_paths.py", "set", "--specs", link)
        self.assertEqual(code, 2, out)

    def test_exec_hands_no_step_a_command_to_run(self):
        for option in ("--agent-command", "--preflight", "--gate-check", "--backlog-check"):
            with self.subTest(option=option):
                code, out = self.run_exec("project_run.py", "start", option, "true")
                self.assertEqual(code, 2, out)
                self.assertIn("hands a step a command to run", out)

    def test_exec_is_refused_when_the_sandboxs_specs_repo_was_changed_to_one_outside_it(self):
        real = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, real, True)
        path = os.path.join(self.sandbox, "loop-home", "repos.json")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        code, out = self.run_exec("loop_paths.py", "show")
        self.assertEqual(code, 0, out)  # as start made it: the correct case
        written = json.dumps(self.specs)[1:-1]  # as JSON holds it: a Windows path has its backslashes doubled
        self.assertIn(written, text)
        changed = text.replace(written, json.dumps(real)[1:-1])
        write(os.path.dirname(path), "repos.json", changed)  # what a session that writes it can do
        code, out = self.run_exec("loop_paths.py", "show")
        self.assertEqual(code, 2, out)
        self.assertIn("outside it", out)

    def test_a_record_rewritten_in_place_keeps_the_sandbox_though_no_name_changed(self):
        self.begin("project-guarded")
        home = os.path.join(self.sandbox, "loop-home")
        record = next(os.path.join(home, name) for name in sorted(os.listdir(home))
                      if os.path.isfile(os.path.join(home, name)))
        with open(record, "a", encoding="utf-8") as handle:
            handle.write(" ")
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, env=self.agent)
        self.assertEqual(code, 2, out + err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_the_gate_lets_exec_and_drive_run_and_still_refuses_any_command_that_sets_the_home(self):
        home = self.person["ENGINEERING_LOOP_HOME"]
        run = os.path.join(SCRIPTS, "dry_run.py")
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home, "CLAUDECODE": "1"}):
            for ok in (f"python3 {run} exec loop_paths.py show", f"python3 {run} exec loop_features.py add --name x",
                       f"python3 {run} drive", f"python3 {run} drive --split tally > run.log 2>&1 &",
                       f"ENGINEERING_LOOP_HOME={home} python3 {os.path.join(SCRIPTS, 'loop_paths.py')} show"):
                with self.subTest(allowed=ok):
                    self.assertEqual(loop_gate.Judge().run(ok, self.production), [])
            for refused in (f"ENGINEERING_LOOP_HOME={self.sandbox}/loop-home python3 {run} exec loop_paths.py show",
                            f"ENGINEERING_LOOP_HOME=/root python3 {run} exec loop_paths.py show",
                            f"ENGINEERING_LOOP_HOME={tempfile.gettempdir()} python3 {run} exec loop_paths.py show",
                            f"export ENGINEERING_LOOP_HOME={self.sandbox}/loop-home; python3 {run} drive",
                            f"unset ENGINEERING_LOOP_HOME; python3 {run} exec loop_paths.py show"):
                with self.subTest(refused=refused):
                    found = loop_gate.Judge().run(refused, self.production)
                    self.assertTrue(any("ENGINEERING_LOOP_HOME" in line for line in found), found)


class Drive(Sandbox):
    """dry_run.py drive: the driver of a driver-led project case with the sandbox's own preflight."""

    def test_the_skills_own_preflight_command_with_its_output_redirected_is_refused_by_the_gate(self):
        self.begin("project-three-items")
        preflight = f'python3 {os.path.join(SCRIPTS, "dry_run.py")} preflight __FOLDER__'
        command = (f"python3 {os.path.join(SCRIPTS, 'project_run.py')} start --repo {self.production} "
                   f'--preflight "{preflight}" > run.log 2>&1 &')
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.person["ENGINEERING_LOOP_HOME"]}):
            found = loop_gate.Judge().run(command, self.production)
        self.assertTrue(any("is in the engineering-loop plugin this gate runs from" in line for line in found), found)

    def test_drive_prints_the_drivers_command_with_the_sandbox_preflight_and_the_production_repo(self):
        self.begin("project-three-items")
        code, out, err = run_script("dry_run.py", "drive", "--dry", env=self.person)
        self.assertEqual(code, 0, err)
        command = next(row for row in out.splitlines() if row.startswith("driver command: "))
        argv = shlex.split(command.split(": ", 1)[1])  # read back: a Windows path is quoted in the printed line
        at = argv.index("start")
        self.assertEqual(os.path.basename(argv[at - 1]), "project_run.py", out)
        self.assertEqual(argv[at + 1:at + 4], ["--repo", self.production, "--preflight"], out)
        preflight = shlex.split(argv[at + 4])
        self.assertEqual(os.path.basename(preflight[-3]), "dry_run.py", out)
        self.assertEqual(preflight[-2:], ["preflight", "__FOLDER__"], out)
        self.assertIn(f"loop home: {os.path.join(self.sandbox, 'loop-home')}", out)
        self.assertNotIn("ENGINEERING_LOOP_HOME=", out)

    def test_drive_refuses_a_case_that_is_not_a_project_and_an_agent_led_sandbox(self):
        self.begin("word-count")
        code, _, err = run_script("dry_run.py", "drive", "--dry", env=self.person)
        self.assertEqual(code, 2)
        self.assertIn("is not a project dry run", err)
        other = os.path.join(os.path.dirname(self.sandbox), "led")
        self.assertEqual(run_script("dry_run.py", "start", "--dir", other, "--case", "project-three-items", "--lead",
                                    "agent", *MODELS, env=self.person)[0], 0)
        code, _, err = run_script("dry_run.py", "drive", "--dry", "--dir", other, env=self.person)
        self.assertEqual(code, 2)
        self.assertIn("agent-led", err)

    def test_drive_on_layout_2_picks_the_one_project_split_and_names_it(self):
        self.begin("project-guarded")
        code, out, err = run_script("dry_run.py", "drive", "--dry", env=self.person)
        self.assertEqual(code, 0, err)
        self.assertIn("--split tally", out)
        code, _, err = run_script("dry_run.py", "drive", "--dry", "--split", "nope", env=self.person)
        self.assertEqual(code, 2)
        self.assertIn("name the split to drive with --split", err)

    def test_drive_starts_the_driver_in_the_sandbox_home_with_the_sandbox_preflight(self):
        self.begin("project-three-items")
        bin_ = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, bin_, True)
        # a Python stand-in: Windows finds no "#!/bin/sh" file on PATH, and starts only an .exe by a bare name
        stand_in(bin_, "claude", "#!{python}\nimport sys\nprint('{\"session_id\": \"x\"}')\nsys.exit(1)\n")
        exe_stand_in(bin_, "claude")
        env = {**self.person, **AGENT_SIGNAL, "PATH": bin_ + os.pathsep + os.environ["PATH"]}
        code, out, err = run_script("dry_run.py", "drive", *MODELS, env=env)
        self.assertNotIn("no specs repo", out + err)
        self.assertNotIn("is not a dry-run sandbox", out + err)
        self.assertIn("W001", out + err)  # the driver reached its first item: the sandbox preflight passed there
        self.assertTrue(os.path.isdir(os.path.join(self.sandbox, "loop-home", "project-run")))
        self.assertFalse(os.path.exists(os.path.join(self.person["ENGINEERING_LOOP_HOME"], "project-run")))


class Clean(Sandbox):
    """B4: which sandbox a plain clean removes: one built and never used, never one a run worked in or failed in."""

    def clean(self, *args):
        """Run dry_run.py clean as an agent's shell does; return (code, output)."""
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, *args, env={**self.person, **AGENT_SIGNAL})
        return code, out + err

    def test_a_sandbox_that_was_built_and_never_used_is_removed_by_a_plain_clean(self):
        self.begin("project-guarded")
        code, out = self.clean()
        self.assertEqual(code, 0, out)  # before: "has a dry run that never reported ... left alone" (B4)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_a_failed_report_keeps_the_sandbox_even_of_a_run_nothing_was_done_in(self):
        self.begin("word-count")
        self.assertEqual(self.report()[0], 1)
        code, out = self.clean()
        self.assertEqual(code, 2, out)
        self.assertIn("a failed dry run, which is evidence", out)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_sandbox_a_run_worked_in_stays_when_it_never_reported(self):
        self.begin("csv-totals")
        self.git(self.production, "checkout", "-q", "-b", "loop/001-csv-totals")
        code, out = self.clean()
        self.assertEqual(code, 2, out)
        self.assertIn("never reported", out)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_each_kind_of_change_since_start_keeps_the_sandbox(self):
        changes = {
            "a file in the production repo": lambda: write(self.production, "new.txt", "x\n"),
            "a file in the specs repo": lambda: write(self.specs, "note.md", "x\n"),
            "a ref in the origin": lambda: self.git(os.path.join(self.sandbox, "origin.git"), "branch", "extra", "main"),
            "a folder in the sandbox, as a lead run makes": lambda: os.makedirs(os.path.join(self.sandbox, "lead")),
            "a folder in its loop home": lambda: os.makedirs(os.path.join(self.sandbox, "loop-home", "project-run")),
        }
        for what, change in changes.items():
            with self.subTest(change=what):
                self.begin("word-count")
                change()
                code, out = self.clean()
                self.assertEqual(code, 2, out)
                self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_sandbox_with_no_record_of_what_start_built_is_not_untouched(self):
        self.begin("word-count")
        record = os.path.join(self.person["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json")
        with open(record, encoding="utf-8") as handle:
            found = json.load(handle)
        for entry in found.values():
            entry.pop("built", None)
        write(os.path.dirname(record), os.path.basename(record), json.dumps(found))
        code, out = self.clean()
        self.assertEqual(code, 2, out)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_run_that_passes_is_cleaned_as_before(self):
        self.begin()
        self.complete(agents=["implementer-agent"])
        self.assertEqual(self.report()[0], 0)
        code, out = self.clean()
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_only_a_person_removes_a_failed_sandbox(self):
        self.begin("csv-totals")
        self.git(self.production, "checkout", "-q", "-b", "loop/001-csv-totals")
        self.assertEqual(self.report()[0], 1)
        self.assertEqual(self.clean()[0], 2)
        code, out = self.clean("--failed-too")  # an agent's shell with no grant
        self.assertEqual(code, 1, out)
        self.assertTrue(os.path.isdir(self.sandbox))

    def complete(self, files=None, agents=()):
        """Play the agent through a whole run, the loop's scripts run through exec as a session runs them."""
        with mock.patch.object(self, "env", {**self.person, **AGENT_SIGNAL}, create=True):
            return super().complete(files, agents)

    def run_in_production(self, name, *args):
        """Run a loop script of the run through dry_run.py exec, with no home set (as a session does)."""
        code, out, err = run_script("dry_run.py", "exec", name, *args, cwd=self.production,
                                    env={**self.person, **AGENT_SIGNAL})
        self.assertEqual(code, 0, out + err)
        return out


class Stages(unittest.TestCase):
    """C-D-s3: a project of more than one split starts each report line with the split's name."""

    def test_a_stage_line_that_starts_with_a_splits_name_shows_a_stage_ran(self):
        self.assertTrue(dry_run.stages_ran([("tally: a loop/001-x branch holds the work", True, "")]))
        self.assertTrue(dry_run.stages_ran([("report: run-summary.md names the agents", True, "")]))
        self.assertTrue(dry_run.stages_ran([("a loop/001-x branch holds the work", True, "")]))

    def test_a_failed_line_a_line_of_no_stage_and_a_name_alone_show_none(self):
        self.assertFalse(dry_run.stages_ran([("tally: a loop/001-x branch holds the work", False, "")]))
        self.assertFalse(dry_run.stages_ran([("tally: the specs repo is committed", True, "")]))
        self.assertFalse(dry_run.stages_ran([("a loop/ is only the start of a word", False, "")]))
        self.assertFalse(dry_run.stages_ran([("tally a loop/001-x with no colon", True, "")]))


class Notes(Sandbox):
    """C-S-n13: the notes cut each row at 120 characters, so not every denied call reached the person."""

    def notes(self, rows):
        """Write lead/notes.json with an outputs row and run dry_run.py notes; return its output."""
        write(self.sandbox, "lead/notes.json", json.dumps({"items": [], "outputs": rows, "lead": [], "denied_total": 6}))
        code, out, err = run_script("dry_run.py", "notes", self.sandbox, env=self.person)
        self.assertEqual(code, 0, err)
        return out

    def test_every_denied_call_of_a_row_is_shown_on_a_line_of_its_own(self):
        self.begin()
        denied = [{"tool": "Bash", "what": f"command number {n} " + "x" * 95} for n in range(6)]
        out = self.notes([{"file": "session-0001.out", "item": "W001", "mode": "auto", "denied": denied}])
        for n in range(6):
            self.assertIn(f"command number {n} ", out)
        self.assertEqual(sum(1 for line in out.splitlines() if "outputs denied" in line), 6)
        self.assertIn("denied calls listed: 6", out)

    def test_a_row_with_no_denied_list_and_a_short_row_are_shown_as_they_were(self):
        self.begin()
        out = self.notes([{"file": "session-0001.out", "item": "W001", "mode": "auto"}])
        self.assertIn('NOTE  outputs: {"file": "session-0001.out", "item": "W001", "mode": "auto"}', out)

    def test_a_control_character_in_a_denied_call_is_escaped(self):
        self.begin()
        row = {"file": "a", "item": "W001", "mode": "auto",
               "denied": [{"tool": "Bash", "what": "echo \x1b[31mred\x1b[0m"}]}
        out = self.notes([row])
        self.assertNotIn("\x1b", out)


class CatchUp(Stepper):
    """B3: a feature that finishes after the project branch moved gets the branch merged into it."""

    CASE = TWO
    SPLITS = {"count-lines": "tally", "line-report": "tally"}
    MODULES = {"count-lines": ("lines", "count_lines"), "line-report": ("words", "format_lines")}
    ORDER = ("count-lines", "line-report")
    FORWARD = "the project branch only moved forward, item by item"

    HOLD = '''
hold = world.get("hold")
if hold and feature == world["held"]:
    open(hold + ".started", "w").close()
    for _ in range(3000):  # as long as a step may take: a slow machine never lets this one go on by itself
        if os.path.exists(hold + ".go"):
            break
        import time; time.sleep(0.1)
    else:
        sys.exit("the hold was never let go")
'''
    CATCH_UP = '''
second = os.path.exists(os.path.join(world["dir"], feature + ".attempt"))
open(os.path.join(world["dir"], feature + ".attempt"), "w").close()
if second:
    git("fetch", "-q", "origin")
    try:
        git("merge", "--no-edit", "origin/project/tally")
    except subprocess.CalledProcessError:
        path = os.path.join(cwd, "tally", module + ".py")
        open(path, "w").write('"""One piece of tally."""\\n\\n\\ndef count_lines():\\n    return True\\n\\n\\n'
                              'def format_lines():\\n    return True\\n')
        git("add", "-A")
        git("commit", "-q", "-m", "merge the project branch")
    git("push", "-q", "origin", "loop/%s:refs/heads/loop/%s" % (feature, feature))
    tip = git("rev-parse", "HEAD")
    open(os.path.join(spec, "verify.md"), "w").write("Commit verified: " + tip + "\\n")
    open(os.path.join(spec, "run-summary.md"), "w").write("# Run summary\\n\\nResult: merged\\n")
    paths = [os.path.join(spec, "verify.md"), os.path.join(spec, "run-summary.md")]
    git("add", "--", *paths, repo=world["specs"])
    git("commit", "-q", "-m", "catch up " + feature, "--", *paths, repo=world["specs"])
    json.dump({"feature": feature, "state": "merged", "commit": tip, "reason": None},
              open(os.path.join(spec, "result.json"), "w"))
    print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}, "session_id": session}))
    sys.exit(0)
'''

    def hold_back(self, conflict):
        """Write the stand-in that holds line-report until count-lines is delivered, so it finishes behind the tip."""
        agent = AGENT.replace("write = lambda", self.HOLD + (self.CATCH_UP if conflict else "") + "write = lambda", 1)
        world = load(self.env["WORLD"])
        world.update(hold=os.path.join(self.sandbox, "hold"), held="line-report", dir=self.sandbox)
        if conflict:
            world["modules"] = {"count-lines": ["lines", "count_lines"], "line-report": ["lines", "format_lines"]}
        write(self.sandbox, "world.json", json.dumps(world))
        write(self.sandbox, "agent.py", agent)

    def deliver_behind(self):
        """Lead each split with line-report's session started first and finished after count-lines is delivered."""
        hold = os.path.join(self.sandbox, "hold")
        for name in ("start", "tip"):
            code, out = self.step(name)
            self.assertEqual(code, 0, f"{name}: {out}")
        slow = {}
        thread = threading.Thread(target=lambda: slow.update(done=self.step("run", "--feature", "line-report")))
        thread.start()
        try:
            while thread.is_alive() and not os.path.exists(hold + ".started"):  # the step's own time limit bounds it
                time.sleep(0.1)
            self.assertTrue(os.path.exists(hold + ".started"),
                            f"line-report's session never started; its run answered: {slow.get('done')}")
            code, out = self.step("run", "--feature", "count-lines")
            print(f"held run alive after count-lines: {thread.is_alive()}", file=sys.stderr, flush=True)
            self.assertEqual(code, 0, f"run --feature count-lines: {out}")
        finally:
            open(hold + ".go", "w").close()
            thread.join()
        return slow["done"]

    def finish(self):
        """Finish the split, judge the record, and return the report's text."""
        code, out = self.step("finish")
        self.assertEqual(code, 0, out)
        self.judge()
        code, out = self.report("--lead", "agent")
        return code, out

    def status(self):
        """Return the split's status.json."""
        return load(os.path.join(self.folder, "tally", "status.json"))

    def test_the_drivers_catch_up_merge_is_the_features_own_commit_and_the_report_passes(self):
        self.hold_back(conflict=False)
        code, out = self.deliver_behind()
        self.assertEqual(code, 0, out)
        self.assertIn("the driver merged it in with no conflict", out)
        entry = self.status()["items"]["line-report"]
        self.assertTrue(entry.get("driver_merge"))
        code, report = self.finish()
        self.assertEqual(code, 0, report)  # before: fail on the forward-only line, and on the two checks behind it
        self.assertIn(f"pass  {self.FORWARD}", report)
        self.assertIn("pass  every commit on the project branch is held by an item branch", report)
        self.assertIn("pass  line-report's item branch holds the same commit", report)
        self.assertIn("pass  project-verify.md passes project_verify.py check", report)

    def test_a_catch_up_session_that_merges_the_branch_in_by_hand_passes_too(self):
        self.hold_back(conflict=True)
        code, out = self.deliver_behind()
        self.assertEqual(code, 1, out)
        self.assertIn("line-report: parked (project branch moved)", out)
        code, out = self.step("run", "--feature", "line-report")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status()["items"]["line-report"]["state"], "merged")
        code, report = self.finish()
        self.assertEqual(code, 0, report)
        self.assertIn(f"pass  {self.FORWARD}", report)
        self.assertIn("pass  project-verify.md passes project_verify.py check", report)  # the guard block is whole

    def test_a_merge_commit_no_item_owns_still_fails_the_forward_only_line(self):
        self.hold_back(conflict=False)
        self.assertEqual(self.deliver_behind()[0], 0)
        self.assertEqual(self.finish()[0], 0)
        status = self.status()
        del status["items"]["line-report"]["driver_merge"]  # the record no longer explains the merge
        write(os.path.join(self.folder, "tally"), "status.json", json.dumps(status, indent=2))
        code, report = self.report("--lead", "agent")
        self.assertEqual(code, 1, report)
        self.assertIn(f"fail  {self.FORWARD}", report)
        self.assertIn("merge commits: ", report)

    def test_a_foreign_merge_pushed_to_the_project_branch_fails_it(self):
        self.deliver()
        origin = os.path.join(self.sandbox, "origin.git")
        tip, base = (self.git(origin, "rev-parse", ref) for ref in ("project/tally", "main"))
        tree = self.git(origin, "rev-parse", tip + "^{tree}")
        merge = self.git(origin, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit-tree", tree, "-p", tip,
                         "-p", base, "-m", "a merge no feature made")
        self.git(origin, "update-ref", "refs/heads/project/tally", merge)
        code, report = self.report("--lead", "agent")
        self.assertEqual(code, 1, report)
        self.assertIn(f"fail  {self.FORWARD}", report)

    def test_a_merge_of_the_tip_into_the_feature_whose_branch_does_not_hold_it_fails_the_branch_check(self):
        self.hold_back(conflict=False)
        self.assertEqual(self.deliver_behind()[0], 0)
        origin = os.path.join(self.sandbox, "origin.git")
        self.git(origin, "update-ref", "refs/heads/loop/line-report", self.git(origin, "rev-parse", "main"))
        code, report = self.finish()
        self.assertEqual(code, 1, report)
        self.assertIn("fail  line-report's item branch holds the same commit", report)

    def test_a_straight_run_with_no_catch_up_passes_as_before(self):
        self.deliver()
        code, report = self.report("--lead", "agent")
        self.assertEqual(code, 0, report)
        self.assertIn(f"pass  {self.FORWARD}", report)


if __name__ == "__main__":
    unittest.main()
