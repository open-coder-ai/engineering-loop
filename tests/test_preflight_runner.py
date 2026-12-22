"""EL-ENV: preflight probes the test runner under the item session's environment, reads CI honestly, and keeps its
probe sessions out of the item-session budget."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import preflight
import preflight_ci
import preflight_runner
import project_run
from test_preflight import Case

MODULE = "el_env_hidden_runner"


def user_site(home):
    """Return the user site-packages folder python uses when HOME is `home`."""
    env = {key: value for key, value in os.environ.items() if key != "PYTHONUSERBASE"}
    env.update(HOME=home, PYTHONNOUSERSITE="")
    env.pop("PYTHONNOUSERSITE")
    code = "import site; print(site.getusersitepackages())"
    return subprocess.run(["python3", "-c", code], capture_output=True, text=True, env=env, check=True).stdout.strip()


class Runner(Case):
    """The runner import is probed before the first item, under PYTHONNOUSERSITE=1, even when the tests wait."""

    def hide_runner_in_the_user_site(self):
        """Put a module only the user site holds; return the home that has it and a python that sees it by default."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(user_site(home.name), MODULE + ".py", "")
        patched = mock.patch.dict(os.environ, {"HOME": home.name})
        patched.start()
        self.addCleanup(patched.stop)
        os.environ.pop("PYTHONUSERBASE", None)
        os.environ.pop("PYTHONNOUSERSITE", None)
        return home.name

    def test_the_fixture_is_real_the_module_imports_when_the_user_site_is_on(self):
        self.hide_runner_in_the_user_site()
        done = subprocess.run(["python3", "-c", "import " + MODULE], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_runner_only_the_user_site_holds_fails_with_one_line_naming_the_variable_and_the_fix(self):
        self.hide_runner_in_the_user_site()
        self.set_preflight(**{"Unit tests": f"`python3 -m {MODULE}` (after the skeleton item)"})
        status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "fail")
        self.assertNotIn("\n", message)
        self.assertIn("PYTHONNOUSERSITE=1", message)
        self.assertIn(f"`{MODULE}`", message)
        self.assertIn("not the user site", message)

    def test_the_probe_runs_though_every_test_command_waits_for_the_skeleton_item(self):
        self.set_preflight(**{"Unit tests": "`python3 -m el_env_missing_runner` (after the skeleton item)"})
        status, message = self.status(preflight.check_commands)
        self.assertEqual((status, "PYTHONNOUSERSITE=1" in message), ("fail", True))

    def test_a_runner_that_imports_passes_the_probe_and_says_so(self):
        self.set_preflight(**{"Unit tests": "`python3 -m json` (after the skeleton item)"})
        status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "skipped")
        self.assertIn("json imported under PYTHONNOUSERSITE=1", message)

    def test_the_probe_environment_has_the_variable_the_driver_sets_even_when_the_caller_lacks_it(self):
        seen = []

        def fake(argv, cwd, timeout=120, env=None, shell=False):
            """Record the environment and report an import that works."""
            seen.append(env)
            return 0, ""
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PYTHONNOUSERSITE", None)
            with mock.patch.object(preflight_runner, "run", fake):
                ctx = self.ctx(pre=self.set_preflight())
                self.assertEqual(preflight_runner.probe_runner(ctx, ["python3 -m pytest -q"])[0], "pass")
        self.assertEqual(seen[0]["PYTHONNOUSERSITE"], "1")

    def test_a_command_with_no_runner_is_not_probed(self):
        self.assertIsNone(preflight_runner.runner_of("python3 -m unittest discover"))
        self.assertIsNone(preflight_runner.runner_of("make test"))
        self.assertEqual(preflight_runner.runner_of("pytest -q")[1], "pytest")
        self.assertEqual(preflight_runner.runner_of(".venv/bin/python -m pytest")[1], "pytest")

    def test_an_interpreter_the_install_has_not_made_yet_is_not_probed_and_is_not_a_pass(self):
        ctx = self.ctx()
        status, message = preflight_runner.probe_runner(ctx, [".venv/bin/python -m pytest"])
        self.assertEqual(status, "skipped")
        self.assertIn("not probed", message)

    def test_an_interpreter_path_with_a_slash_is_a_path_where_the_separator_is_a_backslash(self):
        """A test command names `.venv/bin/python` with slashes on every system, so the separator Windows uses is no cue."""
        with mock.patch.object(preflight_runner.os, "sep", "\\"):
            status, message = preflight_runner.probe_runner(self.ctx(), [".venv/bin/python -m pytest"])
        self.assertEqual(status, "skipped")
        self.assertIn("not probed", message)

    def venv_python(self, *folders):
        """Make an empty file at this path under the repo (never run: the probe's run is replaced) and return it."""
        path = os.path.join(self.repo, *folders)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8"):
            pass
        return path

    def probe_with_separator(self, separator, commands):
        """Probe these commands with os.sep as given and the runner call recorded, not made; return (answer, argvs)."""
        argvs = []

        def recording(argv, *args, **kwargs):
            """Record the program the probe would run and say it imported."""
            argvs.append(argv)
            return 0, ""

        with mock.patch.object(preflight_runner.os, "sep", separator), mock.patch.object(preflight_runner, "run", recording):
            return preflight_runner.probe_runner(self.ctx(), commands), argvs

    def test_a_windows_venv_has_its_interpreter_in_scripts_not_bin(self):
        """L4 finding 4: where the separator is a backslash, `.venv/bin/python` is `.venv/Scripts/python.exe`."""
        made = self.venv_python(".venv", "Scripts", "python.exe")
        answer, argvs = self.probe_with_separator("\\", [".venv/bin/python -m pytest"])
        self.assertEqual(answer, ("pass", "pytest imported under PYTHONNOUSERSITE=1, as in an item session"))
        self.assertEqual([os.path.normcase(os.path.normpath(argv[0])) for argv in argvs],
                         [os.path.normcase(os.path.normpath(made))])

    def test_the_bin_form_is_not_taken_for_a_windows_venv_where_the_separator_is_a_slash(self):
        self.venv_python(".venv", "Scripts", "python.exe")
        answer, argvs = self.probe_with_separator("/", [".venv/bin/python -m pytest"])
        self.assertEqual(answer[0], "skipped")
        self.assertEqual(argvs, [])

    def test_with_no_windows_interpreter_either_the_probe_is_skipped_and_names_the_path_it_was_given(self):
        with mock.patch.object(preflight_runner.os, "sep", "\\"):
            status, message = preflight_runner.probe_runner(self.ctx(), [".venv/bin/python -m pytest"])
        self.assertEqual(status, "skipped")
        self.assertIn(".venv/bin/python does not exist yet", message)

    def test_a_runner_not_made_yet_does_not_hide_the_ones_after_it(self):
        """The first runner's interpreter is missing: the second is still probed, and its failure is reported."""
        status, message = preflight_runner.probe_runner(
            self.ctx(), [".venv/bin/python -m pytest", "python3 -m el_env_missing_runner"])
        self.assertEqual(status, "fail")
        self.assertIn("`el_env_missing_runner` does not run", message)

    def test_a_runner_that_passes_after_a_skipped_one_is_a_pass_that_names_what_was_not_probed(self):
        status, message = preflight_runner.probe_runner(
            self.ctx(), [".venv/bin/python -m pytest", "python3 -m json"])
        self.assertEqual(status, "pass")
        self.assertIn("json imported under PYTHONNOUSERSITE=1", message)
        self.assertIn("runner `pytest` not probed: .venv/bin/python does not exist yet", message)


class LatestRun(unittest.TestCase):
    """The newest CI run on a branch is success, failure, blocked, none or unknown, and a run never read is unknown."""

    def ask(self, runs, jobs=None, gh="/usr/bin/gh"):
        """Return latest_run's answer when gh gives `runs` and then `jobs`."""
        def answer(_gh, path):
            """Answer the runs ask with `runs`, the jobs ask with `jobs`, and the required-checks asks with none."""
            if "/rules/branches/" in path:
                return []
            if "/branches/" in path:
                return {"protection": None}
            return jobs if path.endswith("/jobs") else runs

        with mock.patch.object(preflight_ci.interpreter, "present", return_value=gh), \
                mock.patch.object(preflight_ci, "gh_json", side_effect=answer):
            return preflight_ci.latest_run("github.com/o/demo", "main", ("ci",))

    @staticmethod
    def runs_answer(status="completed", conclusion="success"):
        """Return a workflow-runs answer holding one run."""
        return {"workflow_runs": [{"id": 7, "name": "ci", "head_sha": "a" * 40, "status": status,
                                   "conclusion": conclusion}]}

    def test_a_green_run_is_success(self):
        self.assertEqual(self.ask(self.runs_answer())[0], "success")

    def test_a_red_run_with_steps_is_a_failure(self):
        jobs = {"jobs": [{"steps": [{"name": "test"}]}]}
        self.assertEqual(self.ask(self.runs_answer(conclusion="failure"), jobs)[0], "failure")

    def test_a_failed_run_none_of_whose_jobs_started_is_blocked_and_names_billing(self):
        state, detail = self.ask(self.runs_answer(conclusion="failure"), {"jobs": [{"steps": []}, {"steps": []}]})
        self.assertEqual(state, "blocked")
        self.assertIn("billing", detail)

    def test_no_run_a_running_run_and_an_unanswered_ask_are_never_success(self):
        self.assertEqual(self.ask({"workflow_runs": []})[0], "none")
        self.assertEqual(self.ask(self.runs_answer(status="in_progress", conclusion=None))[0], "unknown")
        self.assertEqual(self.ask(None)[0], "unknown")
        self.assertEqual(self.ask(self.runs_answer(), gh=None)[0], "unknown")


class WhichRunsCount(unittest.TestCase):
    """Check 5 judges the CI preflight.md names and the checks GitHub requires, never an unrelated workflow (D-2)."""

    @staticmethod
    def run_of(number, name, conclusion, event="push"):
        """Return a finished workflow run, newest numbers first."""
        return {"id": number, "name": name, "head_sha": "a" * 40, "status": "completed", "event": event,
                "conclusion": conclusion}

    def ask(self, runs, workflows=(), required=(), jobs=None):
        """Return latest_run's answer; `jobs` maps a run id to its job names, `required` is what main requires."""
        jobs = jobs or {}

        def answer(gh, path):
            """Answer the way gh api does for the path asked."""
            if "/rules/branches/" in path:
                return []
            if "/branches/" in path:
                checks = [{"context": name, "app_id": None} for name in required]
                return {"protection": {"required_status_checks": {"enforcement_level": "everyone", "checks": checks}}}
            if path.endswith("/jobs"):
                names = jobs.get(int(path.split("/")[-2]), ["x"])
                return {"jobs": [{"name": name, "steps": [{"name": "run"}]} for name in names]}
            return {"workflow_runs": runs}

        with mock.patch.object(preflight_ci.interpreter, "present", return_value="/usr/bin/gh"), \
                mock.patch.object(preflight_ci, "gh_json", side_effect=answer):
            return preflight_ci.latest_run("github.com/o/demo", "main", workflows)

    def test_an_unrelated_failed_workflow_does_not_fail_the_ci_that_preflight_names(self):
        runs = [self.run_of(9, "Nightly link check", "failure", "schedule"), self.run_of(8, "ci", "success")]
        self.assertEqual(self.ask(runs, workflows=("ci",))[0], "success")

    def test_an_unrelated_failed_workflow_does_not_fail_a_required_check(self):
        runs = [self.run_of(9, "Nightly link check", "failure", "schedule"), self.run_of(8, "CI", "success")]
        self.assertEqual(self.ask(runs, required=("test",), jobs={8: ["test"], 9: ["links"]})[0], "success")

    def test_a_failed_named_workflow_still_fails(self):
        runs = [self.run_of(9, "Nightly link check", "success", "schedule"), self.run_of(8, "ci", "failure")]
        self.assertEqual(self.ask(runs, workflows=("ci",))[0], "failure")

    def test_a_failed_required_check_still_fails(self):
        runs = [self.run_of(9, "docs", "success"), self.run_of(8, "CI", "failure")]
        self.assertEqual(self.ask(runs, required=("test",), jobs={8: ["test"], 9: ["docs"]})[0], "failure")

    def test_a_name_matches_the_workflow_in_any_case_or_by_its_file(self):
        for named in ("ci", "CI", "ci.yml", ".github/workflows/ci.yml"):
            run = dict(self.run_of(8, "CI", "failure"), path=".github/workflows/ci.yml")
            with self.subTest(named=named):
                self.assertEqual(self.ask([self.run_of(9, "Nightly", "success", "schedule"), run],
                                          workflows=(named,))[0], "failure")

    def test_a_named_workflow_no_run_matches_is_unknown_and_says_which(self):
        state, detail = self.ask([self.run_of(9, "Nightly link check", "failure", "schedule")], workflows=("build",))
        self.assertEqual(state, "unknown")
        self.assertIn("no workflow named build ran on main", detail)

    def test_two_workflow_files_sharing_a_name_are_each_judged(self):
        newer = dict(self.run_of(9, "CI", "success"), path=".github/workflows/a.yml")
        older = dict(self.run_of(8, "CI", "failure"), path=".github/workflows/b.yml")
        self.assertEqual(self.ask([newer, older], workflows=("ci",))[0], "failure")

    def test_a_required_check_no_run_has_is_unknown(self):
        runs = [self.run_of(9, "docs", "success")]
        self.assertEqual(self.ask(runs, required=("external/ci",), jobs={9: ["docs"]})[0], "unknown")

    def test_with_nothing_named_and_nothing_required_the_answer_is_unknown_never_a_failure(self):
        runs = [self.run_of(9, "Nightly link check", "failure", "schedule")]
        self.assertEqual(self.ask(runs)[0], "unknown")


class ProbeBudget(unittest.TestCase):
    """A probe session never uses up the project's item-session budget; its spend still counts."""

    def test_probes_leave_the_session_count_and_keep_the_spend(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, True))
        report = '{"usage": {"input_tokens": 7, "output_tokens": 3}, "total_cost_usd": 0.5}'
        for number in (1, 2, 3):
            write(folder, f"preflight-probe-{number}.out", report)
        totals = {"sessions": 0, "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0, "tokens": None}
        counted = project_run.probe_totals({"sessions_dir": folder}, {"totals": totals})
        self.assertEqual((counted["sessions"], counted["probe_sessions"]), (0, 3))
        self.assertEqual((counted["sessions_measured"], counted["sessions_costed"]), (0, 0))
        self.assertAlmostEqual(counted["usd"], 1.5)
        self.assertEqual(counted["tokens"], 30)
        status = {"totals": dict(totals)}
        project_run.count_probes({"sessions_dir": folder}, status)
        self.assertEqual((status["totals"]["sessions"], status["totals"]["probe_sessions"]), (0, 3))

    def test_the_budget_stop_fires_on_item_sessions_alone(self):
        ctx = {"cfg": {"limits": {"sessions": 2, "tokens": None, "hours": None}, "usd_cap": None}}
        totals = {"sessions": 1, "probe_sessions": 5, "sessions_measured": 0, "sessions_costed": 0, "tokens": None}
        with mock.patch.object(project_run, "flying", return_value=[]):
            project_run.budget_stop(ctx, {"totals": totals})  # 1 item session of 2, plus 5 probes: no stop
            totals["sessions"] = 2
            with self.assertRaises(project_run.Stopped):
                project_run.budget_stop(ctx, {"totals": totals})


if __name__ == "__main__":
    unittest.main()
