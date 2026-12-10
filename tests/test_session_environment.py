"""S-B22: an item session is launched with an allowlisted environment, never the person's whole one."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

DUMP = "import json, os; print(json.dumps(dict(os.environ)))"
LEAKS = {"GITHUB_TOKEN": "FAKE_TOKEN", "GH_TOKEN": "FAKE_TOKEN", "AWS_SECRET_ACCESS_KEY": "FAKE_TOKEN",
         "AWS_ACCESS_KEY_ID": "FAKE_TOKEN", "NPM_TOKEN": "FAKE_TOKEN", "MY_SERVICE_PASSWORD": "FAKE_TOKEN",
         "GOOGLE_APPLICATION_CREDENTIALS": "FAKE_TOKEN", "ENGINEERING_LOOP_HOME": "FAKE_HOME"}
KEPT = {"PATH": "/fake/bin", "HOME": "/fake/home", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb",
        "TMPDIR": "/fake/tmp"}
SHAPED = ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "API_KEY", "ACCESS_KEY")


class SessionEnvironment(unittest.TestCase):
    """What the launched session sees, read from a stub command that prints its own environment."""

    def launch(self, named=(), outer=None, agent="claude"):
        """Run one session through run_session() and return the environment the stub printed."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        command = f"{shlex.quote(sys.executable)} -c {shlex.quote(DUMP)} __PROMPT__ __MODE__"
        ctx = {"agent": agent, "commands": ["git status"], "production": tmp, "sessions_dir": os.path.join(tmp, "s"),
               "specs": tmp, "agent_command": command, "status": os.path.join(tmp, "status.json"),
               "status_md": os.path.join(tmp, "status.md"),
               "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                       "session_limits": {"turns": None, "usd": None}, "stall_minutes": None,
                       "session_env": list(named)}}
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "items": {},
                  "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                             "agent_runs": 0}}
        outer = {**KEPT, **LEAKS, **(outer or {})}
        with mock.patch.dict(os.environ, outer, clear=True):
            self.assertTrue(project_run.run_session(ctx, status, "p", {"elapsed": 0.0}))
        with open(os.path.join(ctx["sessions_dir"], "session-0001.out"), encoding="utf-8") as handle:
            return json.loads(handle.read().splitlines()[-1])

    def test_no_token_shaped_variable_and_no_loop_home_reaches_the_session(self):
        seen = self.launch()
        self.assertEqual([name for name in seen if name in LEAKS], [])
        self.assertEqual([name for name in seen if any(word in name.upper() for word in SHAPED)], [])
        self.assertNotIn("ENGINEERING_LOOP_HOME", seen)

    def test_the_names_the_session_needs_pass_through_with_their_values(self):
        seen = self.launch()
        for name, value in KEPT.items():
            self.assertEqual(seen.get(name), value, name)
        self.assertIn("ENGINEERING_LOOP_ALLOWED", seen)  # what the driver itself sets still arrives

    def test_a_named_variable_passes_through_and_an_unnamed_one_does_not(self):
        seen = self.launch(named=["GH_TOKEN", "ENGINEERING_LOOP_HOME"])
        self.assertEqual((seen.get("GH_TOKEN"), seen.get("ENGINEERING_LOOP_HOME")), ("FAKE_TOKEN", "FAKE_HOME"))
        self.assertNotIn("GITHUB_TOKEN", seen)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", seen)

    def test_the_vendor_login_variables_of_the_agent_pass_and_another_agents_do_not(self):
        login = {"ANTHROPIC_API_KEY": "FAKE_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN": "FAKE_TOKEN"}
        self.assertEqual(sorted(name for name in self.launch(outer=login) if name in login), sorted(login))
        self.assertEqual([name for name in self.launch(outer=login, agent="other") if name in login], [])

    def test_a_name_matches_without_regard_to_case(self):
        seen = project_run.session_environment("claude", ["my_extra"], {"MY_EXTRA": "1", "path": "/x", "OTHER": "2"})
        self.assertEqual(seen, {"MY_EXTRA": "1", "path": "/x"})

    def test_the_allowlist_is_a_data_file_and_each_name_in_it_says_why(self):
        with open(project_run.SESSION_ENV, encoding="utf-8") as handle:
            data = json.load(handle)
        for group in (data["names"], data["prefixes"], *data["vendor"].values()):
            self.assertTrue(group)
            self.assertTrue(all(isinstance(why, str) and why for why in group.values()))

    def test_without_the_file_no_session_starts(self):
        with mock.patch.object(project_run, "SESSION_ENV", os.path.join(tempfile.gettempdir(), "none-here.json")):
            with self.assertRaises(project_run.Refused):
                project_run.session_environment("claude")


class SessionEnvironmentLine(unittest.TestCase):
    """The preflight.md line that names extra variables."""

    def read(self, value):
        """Return the names read from a preflight with this line (None: the line is left out)."""
        return project_run.read_preflight(preflight(**{"Session environment": value}))["session_env"]

    def test_names_are_read_from_the_line_and_none_or_no_line_is_empty(self):
        self.assertEqual(self.read("GH_TOKEN, AWS_PROFILE"), ["GH_TOKEN", "AWS_PROFILE"])
        self.assertEqual(self.read("[GH_TOKEN]"), ["GH_TOKEN"])
        self.assertEqual(self.read("[none]"), [])
        self.assertEqual(self.read(None), [])

    def test_a_value_or_a_pattern_in_the_line_is_refused(self):
        for bad in ("GH_TOKEN=FAKE_TOKEN", "AWS_*", "A-B"):
            with self.assertRaises(project_run.Refused, msg=bad):
                self.read(bad)


if __name__ == "__main__":
    unittest.main()
