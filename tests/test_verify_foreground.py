"""EL-VER: a verifier is never killed by print mode: the skill rule, the driver's reason and the allow-list."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODELS, SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run
import project_run_usage

PLUGIN = os.path.dirname(SCRIPTS)
VERIFY = os.path.join(PLUGIN, "skills", "verify")
STARTED = {"type": "system", "subtype": "task_started", "task_id": "t1", "task_type": "local_agent"}
DONE = {"type": "system", "subtype": "task_notification", "task_id": "t1", "status": "completed"}
LAUNCH = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u1", "name": "Agent", "input": {
    "subagent_type": "engineering-loop:verifier-agent", "run_in_background": True}}]}}
FOREGROUND = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u2", "name": "Agent", "input": {
    "subagent_type": "engineering-loop:verifier-agent"}}]}}


ERR = ('Background tasks still running 10m after the last turn (subagent "Verify spec 002 on checkout"); stopping '
       'them. Set CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 to wait indefinitely.\n')
RESULT = json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 1.5,
                     "usage": {"input_tokens": 3, "output_tokens": 4}}) + "\n"


def stream(*rows):
    """Return rows as the lines of a stream-json output."""
    return "\n".join(json.dumps(row) for row in rows) + "\n"


def read(*parts):
    """Return a plugin file's text."""
    with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as handle:
        return handle.read()


class SkillRule(unittest.TestCase):
    """The rule is written where the orchestrator and the verifier read it."""

    def test_verify_starts_the_verifier_in_the_foreground_and_never_ends_the_turn_while_it_runs(self):
        text = " ".join(read("skills", "verify", "SKILL.md").split())
        self.assertIn("`engineering-loop:verifier-agent` **in the foreground**", text)
        self.assertIn("never `run_in_background`, never end your turn while it or any other subagent or background "
                      "command is live", text)
        self.assertIn("print mode stops background work after 10 minutes of idle waiting", text)

    def test_the_verifier_agent_never_starts_background_work_or_ends_with_it_running(self):
        text = " ".join(read("skills", "verify", "agents", "verifier-agent.md").split())
        self.assertIn("Start a background command or subagent, or end your reply while one is still running", text)


class Reason(unittest.TestCase):
    """The failure reason names a session that ended with a subagent running."""

    def test_a_background_subagent_that_never_reported_is_left(self):
        self.assertTrue(project_run_usage.subagent_left(stream(LAUNCH)))
        self.assertTrue(project_run_usage.subagent_left(stream(LAUNCH, STARTED)))

    def test_a_finished_or_foreground_subagent_is_not_left(self):
        self.assertFalse(project_run_usage.subagent_left(stream(LAUNCH, STARTED, DONE)))
        self.assertFalse(project_run_usage.subagent_left(stream(FOREGROUND)))
        self.assertFalse(project_run_usage.subagent_left("not json\n[1]\n"))
        self.assertFalse(project_run_usage.subagent_left(""))

    def test_a_shell_task_is_not_a_subagent(self):
        shell = {**STARTED, "task_type": "local_bash"}
        self.assertFalse(project_run_usage.subagent_left(stream(shell)))

    def test_the_reason_says_so_instead_of_ended_without_a_result(self):
        ctx = {"cfg": {"hours": 1.0}}
        why, _ = project_run.attempt_check(ctx, {"attempts": 2, "subagent_ended": 1}, None)
        self.assertTrue(why.startswith("a session ended while a subagent was running"), why)
        self.assertNotIn("ended twice without a result", why)
        why, _ = project_run.attempt_check(ctx, {"attempts": 2}, None)
        self.assertEqual(why, "ended twice without a result")

    def test_print_mode_stderr_names_the_subagent_it_stopped(self):
        names = project_run_usage.stopped_subagents(ERR)
        self.assertEqual(names, ["Verify spec 002 on checkout"])
        self.assertEqual(project_run_usage.stopped_subagents("Background tasks still running 10m after the last turn "
                                                             '(subagent "a (b)", subagent "c"); stopping them.'),
                         ["a (b)", "c"])
        self.assertEqual(project_run_usage.stopped_subagents("Background tasks still running 10m after the last turn "
                                                             "(command: npm run dev); stopping them."), [])
        self.assertEqual(project_run_usage.stopped_subagents("a subagent \"x\" is running\n"), [])

    def test_the_reason_names_the_subagent_from_stderr(self):
        entry = {}
        project_run_usage.subagent_seen(entry, RESULT, ERR)
        why = project_run_usage.ended_reason(entry)
        self.assertTrue(why.startswith('a session ended while a subagent was running ("Verify spec 002 on checkout")'),
                        why)
        self.assertNotIn("ended twice without a result", why)

    def test_a_json_result_and_a_clean_stderr_leave_the_item_alone(self):
        entry = {}
        project_run_usage.subagent_seen(entry, RESULT, "")
        self.assertEqual(entry, {})

    def run_stub(self, out, err):
        """Run one session whose command prints out and err; return the item's entry."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        code = shlex.quote("import sys; sys.stdout.write(sys.argv[1]); sys.stderr.write(sys.argv[2])")
        command = f"{shlex.quote(sys.executable)} -c {code} {shlex.quote(out)} {shlex.quote(err)}"
        ctx = {"agent": "claude", "commands": ["git status"], "production": tmp, "sessions_dir": os.path.join(tmp, "s"),
               "specs": tmp, "agent_command": command, "status": os.path.join(tmp, "status.json"),
               "status_md": os.path.join(tmp, "status.md"),
               "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                       "session_limits": {"turns": None, "usd": None}, "stall_minutes": None, "session_env": []}}
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                  "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                             "agent_runs": 0}}
        entry = {"elapsed": 0.0}
        with mock.patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}):
            self.assertTrue(project_run.run_session(ctx, status, "p", entry))
        return entry

    def test_a_real_print_mode_session_is_counted_from_its_stderr_line(self):
        entry = self.run_stub(RESULT, ERR)
        self.assertEqual((entry.get("subagent_ended"), entry.get("subagent_names")),
                         (1, ["Verify spec 002 on checkout"]))

    def test_a_session_with_a_background_subagent_in_its_stream_is_counted(self):
        self.assertEqual(self.run_stub(stream(LAUNCH), "").get("subagent_ended"), 1)

    def test_a_session_with_a_clean_stderr_is_not_counted(self):
        self.assertNotIn("subagent_ended", self.run_stub(RESULT, ""))


class AllowList(unittest.TestCase):
    """The variable that sets print mode's wait ceiling is on the claude allow-list, with its source."""

    def test_the_ceiling_variable_is_allowed_for_claude_only(self):
        with open(os.path.join(SCRIPTS, "session_env.json"), encoding="utf-8") as handle:
            allowed = json.load(handle)
        name = "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"
        self.assertIn(name, allowed["vendor"]["claude"])
        self.assertIn("code.claude.com/docs/en/env-vars", allowed["vendor"]["claude"][name])
        self.assertTrue(all(name not in names for vendor, names in allowed["vendor"].items() if vendor != "claude"))
        self.assertNotIn(name, allowed["names"])

    def test_it_reaches_a_claude_session_and_no_other_agent(self):
        name = "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"
        with mock.patch.dict(os.environ, {"PATH": "/fake/bin", name: "0"}, clear=True):
            self.assertEqual(project_run.session_environment("claude", [], override=None).get(name), "0")
            self.assertNotIn(name, project_run.session_environment("codex", [], override=None))


if __name__ == "__main__":
    unittest.main()
