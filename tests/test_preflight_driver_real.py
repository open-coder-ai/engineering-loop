"""RUN4-START: start runs the real preflight (its real argv, environment, cwd and time limit), and a hand run of the
same preflight sees the same check-6 environment: a pass by hand is a pass under start."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import MODEL_FLAGS, SCRIPTS, stand_in, write
from test_preflight import Case
from test_project_step import BACKLOG, WRAPPER

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import project_run  # noqa: E402

# a `claude` that answers the probe as a session whose hook refused the probe command
CLAUDE = '''#!{python}
import json
print(json.dumps({"type": "result", "result": "Engineering loop: refused. The gate read a command substitution.",
                  "permission_denials": [{"tool_input": {"command": "git $(echo status)"}}]}))
'''
SEE = "import json, os\njson.dump(dict(os.environ), open(%r, 'w'))\n"
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": "", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@x.y",
          "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@x.y"}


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
                               "--specs", self.specs], cwd=self.repo, env=env, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def test_start_passes_the_real_preflight_a_hand_run_passes(self):
        """No --preflight stub: start runs preflight.py with the default argv, and the probe is recorded."""
        self.set_preflight(**{"Unit tests": f'`python3 -c "{SameEnvironment.SEES}"`'})  # exits 7 unless NOUSERSITE=1,
        write(self.folder, "backlog.md", BACKLOG)  # DONTWRITEBYTECODE=1 and no pycache prefix: the same by hand
        self.approve()
        code, out = self.hand(self.env)
        self.assertEqual(code, 0, out)
        overrides = write(self.tools, "ov.json", json.dumps({"gh": self.gh}))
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
