"""S-B22: an item session is launched with an allowlisted environment, never the person's whole one."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODELS, SCRIPTS, script_command
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import loop_paths
import project_run

DUMP = "import json, os; print(json.dumps(dict(os.environ)))"
LEAKS = {"GITHUB_TOKEN": "FAKE_TOKEN", "GH_TOKEN": "FAKE_TOKEN", "AZURE_CLIENT_SECRET": "FAKE_TOKEN",
         "NPM_TOKEN": "FAKE_TOKEN", "MY_SERVICE_PASSWORD": "FAKE_TOKEN", "LC_GITHUB_TOKEN": "FAKE_TOKEN",
         "DATABASE_URL": "FAKE_TOKEN"}
KEPT = {"PATH": "/fake/bin", "HOME": "/fake/home", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb",
        "TMPDIR": "/fake/tmp"}
SHAPED = ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "API_KEY", "ACCESS_KEY")


class SessionEnvironment(unittest.TestCase):
    """What the launched session sees, read from a stub command that prints its own environment."""

    def launch(self, named=(), outer=None, agent="claude", dump=DUMP, custom=True):
        """Run one session through run_session() and return the environment the stub printed."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        stub = os.path.join(tmp, "dump.py")  # a file: -c code holding quotes is no Windows command word
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write(dump)
        command = f"{script_command(stub)} __PROMPT__ __MODE__"
        ctx = {"agent": agent, "commands": ["git status"], "production": tmp, "sessions_dir": os.path.join(tmp, "s"),
               "specs": tmp, "agent_command": command, "status": os.path.join(tmp, "status.json"),
               "status_md": os.path.join(tmp, "status.md"),
               "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                       "session_limits": {"turns": None, "usd": None}, "stall_minutes": None,
                       "session_env": list(named)}}
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                  "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                             "agent_runs": 0}}
        outer = {**KEPT, **LEAKS, **(outer or {})}
        with mock.patch.dict(os.environ, outer, clear=True):
            if custom:
                self.assertTrue(project_run.run_session(ctx, status, "p", {"elapsed": 0.0}))
            else:  # the agent's own command line: stood in for, as it would need the vendor CLI
                ctx["agent_command"] = None
                argv = [sys.executable, "-c", dump]
                with mock.patch.object(project_run, "session_argv", return_value=argv):
                    self.assertTrue(project_run.run_session(ctx, status, "p", {"elapsed": 0.0}))
        with open(os.path.join(ctx["sessions_dir"], "session-0001.out"), encoding="utf-8") as handle:
            return json.loads(handle.read().splitlines()[-1])

    def test_no_token_shaped_variable_reaches_the_session(self):
        seen = self.launch()
        self.assertEqual([name for name in seen if name in LEAKS], [])
        self.assertEqual([name for name in seen if any(word in name.upper() for word in SHAPED)], [])

    def test_the_names_the_session_needs_pass_through_with_their_values(self):
        seen = self.launch()
        for name, value in KEPT.items():
            self.assertEqual(seen.get(name), value, name)
        self.assertIn("ENGINEERING_LOOP_ALLOWED", seen)  # what the driver itself sets still arrives

    def test_a_named_variable_passes_through_and_an_unnamed_one_does_not(self):
        seen = self.launch(named=["GH_TOKEN"])
        self.assertEqual(seen.get("GH_TOKEN"), "FAKE_TOKEN")
        self.assertNotIn("GITHUB_TOKEN", seen)
        self.assertNotIn("AZURE_CLIENT_SECRET", seen)

    def test_the_vendor_login_variables_of_the_agent_pass_and_another_agents_do_not(self):
        login = {"ANTHROPIC_API_KEY": "FAKE_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN": "FAKE_TOKEN"}
        self.assertEqual(sorted(name for name in self.launch(outer=login) if name in login), sorted(login))
        self.assertEqual([name for name in self.launch(outer=login, agent="other") if name in login], [])

    def test_the_providers_login_names_pass_for_claude_and_each_known_agent_has_its_own(self):
        cloud = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "p", "AWS_SECRET_ACCESS_KEY": "FAKE_TOKEN",
                 "GOOGLE_APPLICATION_CREDENTIALS": "/x", "ANTHROPIC_MODEL": "m", "ALL_PROXY": "http://p"}
        self.assertEqual(sorted(name for name in self.launch(outer=cloud) if name in cloud), sorted(cloud))
        with open(project_run.SESSION_ENV, encoding="utf-8") as handle:
            vendors = json.load(handle)["vendor"]
        for agent in ("claude", "cursor", "codex", "devin", "antigravity", "droid", "kimi", "goose"):
            self.assertTrue(vendors.get(agent), agent)

    def test_the_agent_markers_the_person_step_check_reads_are_always_passed(self):
        marks = {"CLAUDECODE": "1", "AI_AGENT": "x", "CHOCK_AGENT_COMMIT": "1"}
        with open(project_run.SESSION_ENV, encoding="utf-8") as handle:
            names = json.load(handle)["names"]
        self.assertEqual([name for name in marks if name not in names], [])
        seen = self.launch(outer=marks)
        self.assertEqual({name: seen.get(name) for name in marks}, marks)

    def test_git_and_ssh_names_pass_and_a_prefix_cannot_carry_a_token(self):
        git = {"SSH_AUTH_SOCK": "/s", "GIT_SSH_COMMAND": "ssh", "GIT_CONFIG_GLOBAL": "/g", "GNUPGHOME": "/h",
               "GPG_TTY": "/dev/tty", "LC_TIME": "C"}
        seen = self.launch(outer=git)
        self.assertEqual({name: seen.get(name) for name in git}, git)
        self.assertNotIn("LC_GITHUB_TOKEN", seen)

    def test_a_custom_loop_home_resolves_to_the_same_folder_in_the_session_as_in_the_driver(self):
        home = os.path.join(tempfile.gettempdir(), "custom-loop-home")
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home}):
            driver = loop_paths.home()
        code = f"import sys; sys.path.insert(0, {SCRIPTS!r}); import loop_paths, json; print(json.dumps(loop_paths.home()))"
        seen = self.launch(outer={"ENGINEERING_LOOP_HOME": home}, dump=code)
        self.assertEqual((seen, driver), (home, home))

    def test_the_note_names_the_preflight_line_for_an_agent_with_no_entry_or_a_command_and_never_refuses(self):
        project_run.NOTED.clear()
        self.addCleanup(project_run.NOTED.clear)
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.launch(agent="other", custom=False)
            self.launch(agent="other", custom=False)
        self.assertEqual(err.getvalue().count("Session environment"), 1)
        project_run.NOTED.clear()
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:  # a vendor entry, but a command in its place
            seen = self.launch(agent="claude", outer={"ANTHROPIC_API_KEY": "FAKE_TOKEN"})
        self.assertEqual(err.getvalue().count("Session environment"), 1)
        self.assertEqual(seen.get("ANTHROPIC_API_KEY"), "FAKE_TOKEN")  # the same names still pass

    def test_a_vendor_agent_on_its_own_command_line_prints_no_note(self):
        project_run.NOTED.clear()
        self.addCleanup(project_run.NOTED.clear)
        with mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.launch(agent="claude", custom=False)
        self.assertEqual(err.getvalue(), "")

    def test_a_name_matches_without_regard_to_case(self):
        seen = project_run.session_environment("claude", ["my_extra"], {"MY_EXTRA": "1", "path": "/x", "OTHER": "2"})
        self.assertEqual(seen, {"MY_EXTRA": "1", "path": "/x"})

    def test_the_allowlist_is_a_data_file_and_each_name_in_it_says_why(self):
        with open(project_run.SESSION_ENV, encoding="utf-8") as handle:
            data = json.load(handle)
        for group in (data["names"], *data["vendor"].values()):
            self.assertTrue(group)
            self.assertTrue(all(isinstance(why, str) and why for why in group.values()))

    def test_without_the_file_no_session_starts(self):
        gone = os.path.join(tempfile.gettempdir(), "none-here.json")
        with mock.patch.object(project_run, "SESSION_ENV", gone), self.assertRaises(project_run.Refused):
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
