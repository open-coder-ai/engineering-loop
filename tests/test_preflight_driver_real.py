"""RUN4-START: start runs the real preflight (its real argv, environment, cwd and time limit), and a hand run of the
same preflight sees the same check-6 environment: a pass by hand is a pass under start."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODEL_FLAGS, SCRIPTS, allow_remote, person_only, script_command, stand_in, write
from test_preflight import GH, WORKFLOW, Case, preflight_text
from test_preflight_layout2 import Layout2
from test_project_step import BACKLOG, WRAPPER

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import preflight_runner  # noqa: E402
import project_run  # noqa: E402
from loop_md import command_value  # noqa: E402

# a `claude` that answers the probe as a session whose hook refused the probe command
CLAUDE = '''#!{python}
import json
print(json.dumps({"type": "result", "result": "Engineering loop: refused. The gate read a command substitution.",
                  "permission_denials": [{"tool_input": {"command": "git $(echo status)"}}]}))
'''
SEE = "import json, os\njson.dump(dict(os.environ), open(%r, 'w'))\n"
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": "", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@x.y",
          "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@x.y"}


def named(case):
    """Return the preflight's own options that name the stand-ins by path, on Windows only: a bare name reaches only an
    .exe there, so a stand-in gh or claude first on PATH is never what runs."""
    if os.name != "nt":
        return []
    claude = os.path.join(case.tools, "claude")
    return ["--gh", script_command(case.gh), "--agent-command", f"{script_command(claude)} __PROMPT__ __MODE__"]


def overrides_for(case):
    """Write the driver's overrides: the stand-in gh, and on Windows the preflight's argv that names the stand-ins."""
    over = {"gh": case.gh}
    if named(case):
        over["preflight"] = command_value([*project_run.PREFLIGHT, *named(case)])
    return write(case.tools, "ov.json", json.dumps(over))


class RealPreflight(Case):
    """The passing layout-1 fixture, with stand-in gh and claude first on PATH and nothing else replaced."""

    def setUp(self):
        """Add the stand-in claude and the backlog, and approve again."""
        super().setUp()
        stand_in(self.tools, "claude", CLAUDE)
        write(self.folder, "backlog.md", BACKLOG)
        self.approve()
        self.env = {**os.environ, "PATH": self.tools + os.pathsep + os.environ["PATH"], **PERSON}

    def hand(self, env):
        """Run preflight.py by hand, as a person does, in the production repo; return (exit code, output)."""
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "preflight.py"), "check", self.folder,
                               "--specs", self.specs, *named(self)], cwd=self.repo, env=env, capture_output=True,
                              text=True)
        return done.returncode, done.stdout + done.stderr

    def test_start_passes_the_real_preflight_a_hand_run_passes(self):
        """No --preflight stub: start runs preflight.py with the default argv, and the probe is recorded."""
        self.set_preflight(**{"Unit tests": f'`python3 -c "{SameEnvironment.SEES}"`'})  # exits 7 unless NOUSERSITE=1,
        write(self.folder, "backlog.md", BACKLOG)  # DONTWRITEBYTECODE=1 and no pycache prefix: the same by hand
        self.approve()
        code, out = self.hand(self.env)
        self.assertEqual(code, 0, out)
        overrides = overrides_for(self)
        # project_step.py's __main__ puts these in os.environ for its children before anything runs; a wrapper that
        # imports it as a module skips that, so set them here exactly as it does
        start_up = ("import os, sys\nsys.path.insert(0, %r)\nimport project_trust\n"
                    "os.environ.update(project_trust.NO_CACHE)\n" % SCRIPTS)
        wrapper = write(self.tools, "w.py", start_up + WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        done = subprocess.run([sys.executable, wrapper, "start", "--repo", self.repo, "--specs", self.specs,
                               *MODEL_FLAGS], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        sessions = [name for _, _, names in os.walk(self.env["ENGINEERING_LOOP_HOME"]) for name in names]
        self.assertTrue(any(name.startswith("preflight-probe-") for name in sessions), sessions)

    def test_start_hands_the_preflight_the_default_argv_the_cwd_and_the_time_limit(self):
        """The argv, cwd and limit start gives the preflight, read from what check_run is called with."""
        self.assertEqual(project_run.PREFLIGHT[-1], "__FOLDER__")
        self.assertTrue(project_run.PREFLIGHT[-2].endswith("preflight.py"))
        seen = {}

        def fake(argv, folder, env=None, base="", timeout=600, cwd=None):
            seen.update(argv=argv, folder=folder, env=env, timeout=timeout, cwd=cwd)
            return 0, ""
        ctx = {"preflight": project_run.PREFLIGHT, "sessions_dir": os.path.join(self.tools, "sess"),
               "cfg": {"suite": ["a", "b"], "usd_cap": None}, "production": self.repo, "project_dir": self.folder,
               "folder": self.folder, "specs": self.specs}
        with mock.patch.object(project_run, "run_command_text", fake), mock.patch.object(project_run, "check_folder",
                                                                                         return_value=self.folder):
            project_run.run_preflight(ctx)
        self.assertEqual(seen["argv"], project_run.PREFLIGHT)
        self.assertEqual(seen["cwd"], self.repo)
        self.assertEqual(seen["timeout"], project_run.preflight_seconds(ctx))
        self.assertIn(project_run.PROBE_OUT, seen["env"])
        self.assertEqual(seen["env"][project_run.ENV_SPECS if hasattr(project_run, "ENV_SPECS") else
                                     "ENGINEERING_LOOP_SPECS"], self.specs)


    def test_a_start_whose_preflight_fails_says_start_again_not_resume(self):
        """C-P1-1b: at start there is no status file, so `resume` is refused: the refusal must not send the person there."""
        self.set_preflight(**{"Unit tests": '`python3 -c "import sys; sys.exit(3)"`'})
        write(self.folder, "backlog.md", BACKLOG)
        self.approve()
        overrides = overrides_for(self)
        wrapper = write(self.tools, "w.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        done = subprocess.run([sys.executable, wrapper, "start", "--repo", self.repo, "--specs", self.specs,
                               *MODEL_FLAGS], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("preflight does not pass (check 6: commands)", done.stderr)
        self.assertIn("then start again", done.stderr)
        self.assertNotIn("resume", done.stderr)
        self.assertNotIn("no longer passes", done.stderr)


class TimeLimit(unittest.TestCase):
    """C-P1-5: the driver lets the preflight run as long as check 6, its runner probes and check 11 may take."""

    def ctx(self, suite, later=()):
        """Return a context whose preflight.md names these test commands."""
        return {"cfg": {"suite": list(suite), "later": list(later)}}

    def test_each_distinct_runner_probe_adds_its_own_limit_and_a_repeated_runner_adds_nothing(self):
        plain = project_run.preflight_seconds(self.ctx(["make test", "make lint"]))
        self.assertEqual(plain, project_run.COMMAND_SECONDS * 4 + project_run.MARGIN_SECONDS)
        named = ["pytest -q", "python3 -m ruff check", "python3 -m mypy ."]
        self.assertEqual(project_run.preflight_seconds(self.ctx(named)),
                         project_run.COMMAND_SECONDS * 5 + project_run.RUNNER_SECONDS * 3 + project_run.MARGIN_SECONDS)
        again = named + ["pytest tests", "python3 -m ruff format --check"]
        self.assertEqual(project_run.preflight_seconds(self.ctx(again)),
                         project_run.COMMAND_SECONDS * 7 + project_run.RUNNER_SECONDS * 3 + project_run.MARGIN_SECONDS)

    def test_a_runner_of_a_command_that_waits_for_the_skeleton_item_is_probed_and_so_counted(self):
        base = project_run.preflight_seconds(self.ctx(["make test"]))
        later = project_run.preflight_seconds(self.ctx(["make test"], ["python3 -m pytest"]))
        self.assertEqual(later - base, project_run.RUNNER_SECONDS)

    def test_the_limit_per_runner_is_the_limit_preflight_gives_each_probe(self):
        """The constant is preflight_runner's own: a probe run under the driver's command limit gets exactly it."""
        seen = []
        ctx = {"root": "/", "timeout": project_run.COMMAND_SECONDS, "pre": preflight_text(), "agent": "claude"}
        with mock.patch.object(preflight_runner, "run", lambda argv, cwd, timeout, env=None: seen.append(timeout)
                               or (0, "")), mock.patch.object(preflight_runner, "made", lambda root, program: program):
            preflight_runner.probe_runner(ctx, ["pytest -q", "python3 -m ruff check", "python3 -m mypy ."])
        self.assertEqual(seen, [project_run.RUNNER_SECONDS] * 3)

    def test_the_limit_covers_the_worst_case_of_six_lines_with_six_runners(self):
        """Six check-6 lines of six runners: each line, the venv, check 11's probe, and 120 s for each runner probe."""
        lines = ["pytest -q", "python3 -m ruff check", "python3 -m mypy .", "python3 -m black --check .",
                 "python3 -m isort --check .", "python3 -m flake8"]
        worst = project_run.COMMAND_SECONDS * (len(lines) + 2) + 120 * len(lines)  # 120: min(timeout, 120) a probe
        self.assertGreaterEqual(project_run.preflight_seconds(self.ctx(lines)), worst + project_run.MARGIN_SECONDS)

    def test_a_correct_preflight_is_never_given_less_than_before(self):
        """Control: with no runner to probe the limit is what it was, so nothing is cut."""
        self.assertEqual(project_run.preflight_seconds(self.ctx(["a", "b", "c"])), 900 * 5 + 600)


class RealPreflightLayout2(Layout2):
    """H-RUN4S2-10: a split of layout 2 that passes the real preflight by hand, started with no preflight stub."""

    def setUp(self):
        """Give the split the origin, specs remote, CI file, hooks and stand-in gh and claude the preflight reads."""
        super().setUp()
        os.rename(os.path.join(self.specs, os.path.basename(self.repo)), os.path.join(self.specs, "demo"))
        self.split = os.path.join(self.specs, "demo", "release-1")  # the project is named by the origin, o/demo
        self.project = os.path.dirname(self.split)
        production, remote, home = (tempfile.TemporaryDirectory() for _ in range(3))
        for one in (production, remote, home):
            self.addCleanup(one.cleanup)
        self.origin = os.path.join(production.name, "o", "demo.git")
        self.git("init", "-q", "--bare", "-b", "main", self.origin)
        self.git("remote", "add", "origin", self.origin)
        self.git("push", "-q", "-u", "origin", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        write(self.repo, ".github/workflows/ci.yml", WORKFLOW)
        self.git("init", "-q", "--bare", "-b", "main", repo=remote.name)
        self.git("remote", "add", "origin", remote.name, repo=self.specs)
        allow_remote(self.origin, home.name)
        allow_remote(remote.name, home.name)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name, "FAKE_AGENT": "hook"})
        patch.start()
        self.addCleanup(patch.stop)
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.tools = tools.name
        self.gh = stand_in(self.tools, "gh", GH)
        stand_in(self.tools, "claude", CLAUDE)
        subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "git-hooks", "install", "--repo",
                        self.repo], check=True, capture_output=True)
        self.env = {**os.environ, "PATH": self.tools + os.pathsep + os.environ["PATH"], **PERSON}
        self.ready("`python3 -c pass`")

    def ready(self, unit_tests):
        """Write the split's preflight.md and rules, and approve the split and its two features, as a person."""
        text = preflight_text(**{"Project branch": "project/release-1", "Unit tests": unit_tests})
        write(self.split, "preflight.md", text.replace("# Preflight: demo", "# Preflight: Demo"))
        write(self.split, "rules.md", "# Rules\n## Sensitive paths\nsecrets/**, .github/**\n")
        self.approve("--features", "project-skeleton,lock-key")
        with open(os.path.join(self.project, "engineering-loop.md"), "a", encoding="utf-8") as handle:
            handle.write("- Sensitive paths: secrets/**, .github/**\n")

    def hand(self):
        """Run preflight.py by hand, as a person does, in the production repo; return (exit code, output)."""
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "preflight.py"), "check", self.split,
                               "--specs", self.specs, *named(self)], cwd=self.repo, env=self.env,
                              capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def start(self):
        """Run `start` for the split with the real preflight: only gh is the stand-in; return the process."""
        overrides = overrides_for(self)
        start_up = ("import os, sys\nsys.path.insert(0, %r)\nimport project_trust\n"
                    "os.environ.update(project_trust.NO_CACHE)\n" % SCRIPTS)
        wrapper = write(self.tools, "w.py", start_up + WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        return subprocess.run([sys.executable, wrapper, "start", "--repo", self.repo, "--specs", self.specs,
                               "--split", "release-1", *MODEL_FLAGS], cwd=self.repo, env=self.env,
                              capture_output=True, text=True)

    @person_only  # setUp approves the split as a person: under an agent that step needs the app's grant
    def test_a_split_that_passes_by_hand_starts_with_the_real_preflight_and_records_its_probe(self):
        code, out = self.hand()
        self.assertEqual(code, 0, out)
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("started: project branch project/release-1", done.stdout)
        with open(os.path.join(self.split, "status.json"), encoding="utf-8") as handle:
            status = json.load(handle)
        self.assertEqual((status["branch"], sorted(status["items"])), ("project/release-1", ["lock-key",
                                                                                          "project-skeleton"]))
        self.assertTrue(self.git("ls-remote", "--heads", self.origin, "project/release-1"))
        sessions = [name for _, _, names in os.walk(os.environ["ENGINEERING_LOOP_HOME"]) for name in names]
        self.assertTrue(any(name.startswith("preflight-probe-") for name in sessions), sessions)

    @person_only  # setUp approves the split as a person: under an agent that step needs the app's grant
    def test_a_split_whose_command_fails_is_refused_at_start_by_the_real_preflight_naming_start(self):
        """Control: the same fixture with a failing Unit tests command is refused: the real preflight is consulted."""
        self.ready('`python3 -c "import sys; sys.exit(3)"`')
        self.assertEqual(self.hand()[0], 1)
        done = self.start()
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("preflight does not pass (check 6: commands)", done.stderr)
        self.assertIn("then start again", done.stderr)
        self.assertNotIn("resume", done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.split, "status.json")))


class SameEnvironment(Case):
    """Check 6's commands see the same PYTHON* variables in a hand run and under the driver."""

    # exits 0 only when the command sees the three variables as the driver's suite does: user site off, no bytecode,
    # and no pycache prefix (the driver's own, private folder)
    SEES = ("import os, sys; sys.exit(0 if (os.environ.get('PYTHONNOUSERSITE'), os.environ.get('PYTHONDONTWRITEBYTECODE'),"
            " os.environ.get('PYTHONPYCACHEPREFIX')) == ('1', '1', None) else 7)")

    def check_6(self, env):
        """Run check 6 under this process environment; return (status, message)."""
        self.set_preflight(**{"Unit tests": f'`python3 -c "{self.SEES}"`'})
        with mock.patch.dict(os.environ):
            for key in ("PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"):
                os.environ.pop(key, None)
            os.environ.update(env)
            return self.status(preflight.check_commands)

    def test_a_hand_run_and_a_driver_run_see_the_same_environment(self):
        driver = {"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": "/driver/private"}
        self.assertEqual(self.check_6({})[0], "pass", self.check_6({}))
        self.assertEqual(self.check_6(driver)[0], "pass", self.check_6(driver))

    def test_the_command_check_itself_fires_when_the_environment_is_not_the_expected_one(self):
        """Control: the same command fails in a plain shell, so the two passes above are not vacuous."""
        done = subprocess.run([sys.executable, "-c", self.SEES], env={k: v for k, v in os.environ.items()
                                                                   if not k.startswith("PYTHON")}, check=False)
        self.assertEqual(done.returncode, 7)


if __name__ == "__main__":
    unittest.main()
