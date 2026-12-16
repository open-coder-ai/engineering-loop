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


class LatestRun(unittest.TestCase):
    """The newest CI run on a branch is success, failure, blocked, none or unknown, and a run never read is unknown."""

    def ask(self, runs, jobs=None, gh="/usr/bin/gh"):
        """Return latest_run's answer when gh gives `runs` and then `jobs`."""
        answers = [runs, jobs]
        with mock.patch.object(preflight_ci.shutil, "which", return_value=gh), \
                mock.patch.object(preflight_ci, "gh_json", side_effect=lambda *a: answers.pop(0)):
            return preflight_ci.latest_run("github.com/o/demo", "main")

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
