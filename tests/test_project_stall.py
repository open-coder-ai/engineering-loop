"""Tests for project_run.py: a stopped session's spend read from its transcripts, and the stall watchdog."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import MODELS, PY, SCRIPTS, script_command

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

SID = "6c10ec8f-4129-47da-a649-f3909c399a4a"
OTHER = "11111111-2222-4333-8444-555555555555"
USAGE = {"input_tokens": 2, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 30,
         "output_tokens_details": {"thinking_tokens": 5}, "service_tier": "standard"}


def row(kind, session=SID, message=None, **extra):
    """Return one transcript row as Claude Code 2.1.330 writes it (the fields the driver does not read are left out)."""
    found = {"type": kind, "sessionId": session, "timestamp": "2026-11-22T04:02:07.412Z", "cwd": "C:\\work\\demo"}
    if message:
        found["message"] = message
    return {**found, **extra}


def assistant(message_id, usage=None, session=SID, **extra):
    """Return an assistant row; one API message is written once per content block, all with the same id and usage."""
    return row("assistant", session, {"id": message_id, "role": "assistant", "model": "claude-sonnet-5-5",
                                      "usage": usage or USAGE}, requestId="req_" + message_id, **extra)


def put_rows(path, rows, partial=""):
    """Write rows as JSON lines, then an unfinished last line when asked (a session killed mid-write)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(item) + "\n" for item in rows) + partial)


class Layout(unittest.TestCase):
    """A projects folder with the layout Claude Code writes, under a throwaway root."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "projects")
        patch = mock.patch.object(project_run, "projects_root", return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def main_path(self, folder="C--work-demo", session=SID):
        """Return where a session's main transcript sits."""
        return os.path.join(self.root, folder, session + ".jsonl")

    def agent_path(self, agent, folder="C--work-demo", session=SID):
        """Return where one sub-agent's transcript sits."""
        return os.path.join(self.root, folder, session, "subagents", f"agent-{agent}.jsonl")


class Recovery(Layout):
    """The usage a transcript records is summed once per message, sub-agents included."""

    def test_the_main_and_the_sub_agent_transcripts_are_summed_with_each_message_counted_once(self):
        put_rows(self.main_path(), [
            row("user"), assistant("msg_1"), assistant("msg_1"), assistant("msg_1"),
            assistant("msg_2", {**USAGE, "output_tokens": 50}),
            row("cost-state", totalCostUSD=1.5), row("cost-state", totalCostUSD=3.25),
        ])
        put_rows(self.agent_path("a1"), [assistant("msg_3", agentId="a1", isSidechain=True)])
        put_rows(self.agent_path("a2"), [assistant("msg_4", agentId="a2"), assistant("msg_4", agentId="a2")])
        found = project_run.recover_usage(SID)
        each = 2 + 100 + 1000 + 30
        self.assertEqual(found["tokens"], each * 3 + (each + 20))
        self.assertEqual(found["cache_read"], 4000)
        self.assertEqual(found["cost"], 3.25)  # the last cost-state: the session and its sub-agents
        self.assertEqual(found["messages"], 4)

    def test_no_cost_is_invented_when_no_transcript_records_one(self):
        put_rows(self.main_path(), [assistant("msg_1")])
        found = project_run.recover_usage(SID)
        self.assertEqual(found["tokens"], 1132)
        self.assertIsNone(found["cost"])

    def test_a_transcript_cut_off_mid_line_and_a_row_without_usage_do_not_stop_the_count(self):
        put_rows(self.main_path(), [assistant("msg_1"), row("assistant", message={"id": "msg_x"}), row("attachment")],
                 partial='{"type": "assistant", "message": {"id": "msg_9", "usa')
        self.assertEqual(project_run.recover_usage(SID)["tokens"], 1132)

    def test_nothing_is_recovered_when_no_transcript_exists_or_it_holds_no_assistant_message(self):
        self.assertIsNone(project_run.recover_usage(SID))
        put_rows(self.main_path(), [row("user"), row("attachment")])
        self.assertIsNone(project_run.recover_usage(SID))
        self.assertIsNone(project_run.recover_usage(None))

    def test_another_session_in_the_same_folder_is_not_counted(self):
        put_rows(self.main_path(), [assistant("msg_1")])
        put_rows(self.main_path(session=OTHER), [assistant("msg_2", session=OTHER)])
        put_rows(self.agent_path("a1", session=OTHER), [assistant("msg_3", session=OTHER)])
        self.assertEqual(project_run.recover_usage(SID)["messages"], 1)

    def test_a_file_the_path_does_not_name_is_found_by_the_session_in_its_rows(self):
        put_rows(os.path.join(self.root, "other-encoding", "renamed.jsonl"), [assistant("msg_1")])
        put_rows(os.path.join(self.root, "other-encoding", "agent-zz.jsonl"), [assistant("msg_2", session=OTHER)])
        self.assertIsNone(project_run.recover_usage(SID))  # without a start time nothing but the path is trusted
        self.assertEqual(project_run.recover_usage(SID, since=time.time() - 60)["messages"], 1)
        self.assertIsNone(project_run.recover_usage(SID, since=time.time() + 60))  # older than the session


class Malformed(Layout):
    """A crafted or damaged transcript never crashes the driver and never inflates the budget."""

    def test_an_unhashable_message_id_and_bad_counts_are_skipped_not_fatal(self):
        bad = {"input_tokens": -5, "output_tokens": "9", "cache_read_input_tokens": 10 ** 12,
               "cache_creation_input_tokens": [1]}
        put_rows(self.main_path(), [
            row("assistant", message={"id": ["x"], "usage": USAGE}), row("assistant", message={"id": {"a": 1}, "usage": bad}),
            row("assistant", message={"usage": {}}), row("assistant", message={"id": "m", "usage": "text"}),
            row("cost-state", totalCostUSD=10 ** 9)])
        found = project_run.recover_usage(SID)
        self.assertEqual(found["tokens"], 1132)
        self.assertIsNone(found["cost"])

    def test_the_default_stall_is_longer_than_a_driver_command(self):
        self.assertGreater(project_run.STALL_MINUTES * 60, project_run.COMMAND_SECONDS)

    def test_a_recovered_session_marks_the_tokens_at_least(self):
        totals = {"sessions": 1, "sessions_measured": 1, "sessions_costed": 1, "sessions_recovered": 1, "tokens": 5,
                  "usd": 1.0, "started_at": project_run.now(), "agent_runs": 0}
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {}, "totals": totals}
        folder = os.path.join(self.tmp, "q")
        os.makedirs(folder)
        project_run.save({"status": os.path.join(folder, "s.json"), "status_md": os.path.join(folder, "s.md")}, status)
        self.assertTrue(totals["tokens_lower_bound"])
        self.assertFalse(totals["usd_lower_bound"])


class Counting(Layout):
    """What recovered usage does to the totals and the status."""

    def totals(self, **more):
        """Return the totals of a project that has started two sessions."""
        return {"sessions": 2, "sessions_measured": 0, "sessions_costed": 0, "tokens": None, "usd": 0.0,
                "cache_read_tokens": 0, "started_at": project_run.now(), "agent_runs": 0, **more}

    def test_recovered_tokens_and_cost_count_against_the_totals(self):
        totals = self.totals()
        project_run.add_usage(totals, "", {"tokens": 500, "cache_read": 400, "cost": 0.5})
        self.assertEqual((totals["tokens"], totals["cache_read_tokens"], totals["usd"]), (500, 400, 0.5))
        self.assertEqual((totals["sessions_measured"], totals["sessions_costed"], totals["sessions_recovered"]),
                         (1, 1, 1))

    def test_recovery_never_replaces_what_the_session_reported(self):
        totals = self.totals()
        reported = json.dumps({"usage": {"input_tokens": 1, "output_tokens": 2}, "total_cost_usd": 0.25})
        project_run.add_usage(totals, reported, {"tokens": 9999, "cache_read": 0, "cost": 9.0})
        self.assertEqual((totals["tokens"], totals["usd"], totals.get("sessions_recovered")), (3, 0.25, None))

    def test_a_recovered_session_without_a_cost_leaves_the_usd_a_lower_bound(self):
        totals = self.totals()
        project_run.add_usage(totals, "", {"tokens": 500, "cache_read": 0, "cost": None})
        self.assertEqual((totals["sessions_measured"], totals["sessions_costed"]), (1, 0))

    def test_the_status_marks_the_totals_at_least_when_a_session_cannot_be_read(self):
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                  "totals": self.totals(sessions_measured=1, sessions_costed=1, tokens=700, usd=0.5)}
        folder = os.path.join(self.tmp, "p")
        os.makedirs(folder)
        ctx = {"status": os.path.join(folder, "status.json"), "status_md": os.path.join(folder, "status.md")}
        project_run.save(ctx, status)
        self.assertEqual((status["totals"]["tokens_lower_bound"], status["totals"]["usd_lower_bound"]), (True, True))
        with open(ctx["status_md"], encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("tokens at least 700", text)
        self.assertIn("usd at least 0.5000", text)
        with open(ctx["status"], encoding="utf-8") as handle:
            self.assertTrue(json.load(handle)["totals"]["tokens_lower_bound"])

    def test_the_status_shows_exact_totals_when_every_session_reported(self):
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                  "totals": self.totals(sessions_measured=2, sessions_costed=2, tokens=700, usd=0.5)}
        text = project_run.render({**status, "totals": {**status["totals"], "tokens_lower_bound": False,
                                                       "usd_lower_bound": False}})
        self.assertIn("tokens 700", text)
        self.assertNotIn("at least", text)


class Command(unittest.TestCase):
    """The session id rides on the command line of a vendor entry only."""

    def test_the_claude_command_carries_the_session_id(self):
        argv = project_run.session_argv("claude", "p", ["git status"], session_id=SID)
        self.assertEqual(argv[argv.index("--session-id") + 1], SID)
        self.assertNotIn("--session-id", project_run.session_argv("claude", "p", ["git status"]))

    def test_an_agent_command_override_gets_no_session_id(self):
        argv = project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__ __MODE__", session_id=SID)
        self.assertNotIn("--session-id", argv)


class Preflight(unittest.TestCase):
    """Stall after: an optional line, a positive whole number of minutes or none."""

    def test_the_default_is_twenty_minutes_and_none_turns_it_off(self):
        from test_project_run import preflight
        self.assertEqual(project_run.read_preflight(preflight())["stall_minutes"], 20)
        self.assertEqual(project_run.read_preflight(preflight(**{"Stall after": "[7] minutes"}))["stall_minutes"], 7)
        self.assertEqual(project_run.read_preflight(preflight(**{"Stall after": "7"}))["stall_minutes"], 7)
        self.assertIsNone(project_run.read_preflight(preflight(**{"Stall after": "none"}))["stall_minutes"])
        self.assertIsNone(project_run.read_preflight(preflight(**{"Stall after": "[none]"}))["stall_minutes"])

    def test_a_stall_line_that_is_not_a_positive_whole_number_or_none_is_refused(self):
        from test_project_run import preflight
        for bad in ("[0] minutes", "[-3] minutes", "[2.5] minutes", "[n] minutes", "soon", "", "[5] hours"):
            with self.assertRaises(project_run.Refused, msg=bad):
                project_run.read_preflight(preflight(**{"Stall after": bad}))

    def test_the_template_carries_the_line_and_it_parses(self):
        path = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(project_run.field(text, "Stall after"), "[20] minutes")
        self.assertEqual(project_run.stall_minutes(project_run.field(text, "Stall after")), 20)


WRITER = """import os, sys, time
path, seconds = sys.argv[1], float(sys.argv[2])
os.makedirs(os.path.dirname(path), exist_ok=True)
end = time.time() + seconds
while time.time() < end:
    with open(path, "a") as handle:
        handle.write('{"type": "attachment", "sessionId": "%s"}\\n' % sys.argv[3])
    time.sleep(0.1)
"""
QUIET = "import sys, time\ntime.sleep(float(sys.argv[1]))\n"


class Watchdog(Layout):
    """Fake sessions with a short minute: a silent one is stopped, one that keeps writing is not."""

    def setUp(self):
        super().setUp()
        for name, value in (("HEARTBEAT", 0.1), ("MINUTE", 0.5)):
            patch = mock.patch.object(project_run, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(project_run.uuid, "uuid4", return_value=SID)
        patch.start()
        self.addCleanup(patch.stop)
        self.writer = os.path.join(self.tmp, "writer.py")
        with open(self.writer, "w", encoding="utf-8") as handle:
            handle.write(WRITER)
        quiet = os.path.join(self.tmp, "quiet.py")  # a file: -c code holding quotes is no Windows command word
        with open(quiet, "w", encoding="utf-8") as handle:
            handle.write(QUIET)
        self.quiet = script_command(quiet)

    def session(self, command, stall=1):
        """Run one session through run_session(); return (finished, entry, status, seconds)."""
        sessions = os.path.join(self.tmp, "sessions")
        ctx = {"agent": "claude", "commands": ["git status"], "production": self.tmp, "sessions_dir": sessions,
               "specs": self.tmp, "agent_command": command, "status": os.path.join(self.tmp, "status.json"),
               "status_md": os.path.join(self.tmp, "status.md"),
               "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                       "session_limits": {"turns": None, "usd": None}, "stall_minutes": stall}}
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                  "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                             "agent_runs": 0}}
        entry = {"elapsed": 0.0}
        begun = time.monotonic()
        finished = project_run.run_session(ctx, status, "p", entry)
        return finished, entry, status, time.monotonic() - begun

    def test_a_session_that_writes_nothing_is_stopped_and_marked_stalled(self):
        finished, entry, status, seconds = self.session(
            f"{self.quiet} 30 __PROMPT__ __MODE__")
        self.assertFalse(finished)
        self.assertEqual(entry["stalled"], 1)
        self.assertLess(seconds, 10)
        self.assertIsNone(status["session"])
        self.assertEqual(entry["session_ids"], [SID])

    def test_a_session_that_keeps_writing_is_not_stopped(self):
        main = self.main_path()
        finished, entry, _, seconds = self.session(
            f"{PY} {shlex.quote(self.writer)} {shlex.quote(main)} 2.5 {SID} __PROMPT__ __MODE__")
        self.assertTrue(finished)
        self.assertNotIn("stalled", entry)
        self.assertGreater(seconds, 2.0)  # it ran 5 times the stall window

    def test_a_session_that_grows_a_sub_agent_transcript_is_not_stopped_either(self):
        finished, entry, _, _ = self.session(
            f"{PY} {shlex.quote(self.writer)} "
            f"{shlex.quote(self.agent_path('a1'))} 2.0 {SID} __PROMPT__ __MODE__")
        self.assertTrue(finished)
        self.assertNotIn("stalled", entry)

    def test_the_run_logs_of_the_items_spec_folders_are_watched_and_older_ones_are_not(self):
        folder = os.path.join(self.tmp, "project-folder")
        log = os.path.join(folder, "0002-item", ".run", "run-log.jsonl")
        old = os.path.join(folder, "0001-old", ".run", "run-log.jsonl")
        for path in (log, old):
            os.makedirs(os.path.dirname(path))
        found = project_run.watched_files({"folder": folder}, {"floor": 1}, SID)
        self.assertIn(log, found)
        self.assertNotIn(old, found)

    def test_none_turns_the_watchdog_off(self):
        finished, entry, _, seconds = self.session(
            f"{self.quiet} 2.0 __PROMPT__ __MODE__", stall=None)
        self.assertTrue(finished)
        self.assertNotIn("stalled", entry)
        self.assertGreater(seconds, 1.5)

    def test_the_default_applies_when_the_context_names_no_stall(self):
        ctx_cfg = project_run.read_preflight(__import__("test_project_run").preflight())
        self.assertEqual(ctx_cfg["stall_minutes"], project_run.STALL_MINUTES)

    def test_a_stalled_sessions_spend_is_recovered_from_its_transcripts(self):
        put_rows(self.main_path(), [assistant("msg_1"), row("cost-state", totalCostUSD=0.75)])
        put_rows(self.agent_path("a1"), [assistant("msg_2")])
        finished, entry, status, _ = self.session(
            f"{self.quiet} 30 __PROMPT__ __MODE__")
        self.assertEqual(entry["stalled"], 1)
        totals = status["totals"]
        self.assertEqual((totals["tokens"], totals["usd"], totals["sessions_measured"], totals["sessions_costed"]),
                         (2264, 0.75, 1, 1))

    def test_a_session_that_ends_without_output_is_counted_from_its_transcripts(self):
        put_rows(self.main_path(), [assistant("msg_1")])
        finished, _, status, _ = self.session(f"{PY} -c pass __PROMPT__ __MODE__", stall=None)
        self.assertTrue(finished)
        self.assertEqual((status["totals"]["tokens"], status["totals"].get("sessions_costed", 0)), (1132, 0))

    def test_a_session_with_no_readable_transcript_stays_unmeasured(self):
        _, _, status, _ = self.session(f"{PY} -c pass __PROMPT__ __MODE__", stall=None)
        self.assertEqual((status["totals"]["tokens"], status["totals"]["sessions_measured"]), (None, 0))


class Item(unittest.TestCase):
    """A stalled session is retried once by itself; a second stall fails the item with a named reason."""

    def drive(self, stalls, attempts=0, ended=None):
        """Run drive_item with sessions that stall the given number of times, then end; return (entry, calls, said)."""
        entry = {"state": "ready", "attempts": attempts, "elapsed": 0.0, "floor": 0, "base": "b", "agent_runs": 0,
                 "reason": None, "spec": None, "commit": None}
        status = {"items": {"W001": entry}, "streak": 0, "approval": "a"}
        ctx = {"cfg": {"hours": 1.0}, "backlog": []}
        left = [stalls]
        done = []

        def session(_ctx, _status, _prompt, held, attempt=False):
            """Stand in for a session: the watchdog ends it while stalls are left."""
            held["attempts"] += attempt  # run_session counts the attempt as it launches
            if left[0]:
                left[0] -= 1
                held["stalled"] = 20
            else:
                done.append(True)

        with mock.patch.multiple(project_run, check_project=mock.DEFAULT, save=mock.DEFAULT, spec_for=mock.DEFAULT,
                                 run_session=mock.DEFAULT, end_item=mock.DEFAULT, result_of=mock.DEFAULT,
                                 own_result=mock.DEFAULT, judge_result=mock.DEFAULT, synced=mock.DEFAULT,
                                 record_item_lock=mock.DEFAULT, open_item=mock.DEFAULT, check_item=mock.DEFAULT,
                                 layout2=mock.DEFAULT) as fakes:
            fakes["open_item"].return_value = (entry, None)
            fakes["spec_for"].return_value = None
            fakes["layout2"].return_value = False
            fakes["own_result"].side_effect = lambda *_: bool(ended and done)
            fakes["run_session"].side_effect = session
            with mock.patch("builtins.print") as said:
                project_run.drive_item(ctx, status, "W001", "prompt")
        return entry, fakes["run_session"].call_count, [call.args[0] for call in said.call_args_list]

    def test_a_first_stall_retries_the_item_once_and_prints_a_line_naming_it(self):
        entry, calls, said = self.drive(1, ended=[True])
        self.assertEqual(calls, 2)
        self.assertEqual(entry["attempts"], 2)  # the retry counts against the item's attempts
        self.assertNotEqual(entry["state"], "failed")
        self.assertIn("W001: stalled, no progress for 20 minutes; the session was ended and the item is retried "
                      "once (attempt 2 of 2)", said)

    def test_a_second_stall_fails_the_item_with_a_named_reason(self):
        entry, calls, said = self.drive(2)
        self.assertEqual(calls, 2)
        self.assertEqual(entry["state"], "failed")
        self.assertEqual(entry["reason"], "stalled: no progress for 20 minutes in each of 2 sessions; raise `Stall "
                         "after:` in preflight.md if this project's commands or replies run longer")
        self.assertTrue(any("stalled again" in line for line in said))

    def test_a_stall_with_no_attempt_left_fails_without_a_third_session(self):
        entry, calls, _ = self.drive(1, attempts=1)
        self.assertEqual(calls, 1)  # attempt 2 is this session; it stalled, and there is no attempt 3
        self.assertEqual(entry["state"], "failed")
        self.assertTrue(entry["reason"].startswith("stalled: no progress for 20 minutes"))
        self.assertNotIn("stalled", entry)


if __name__ == "__main__":
    unittest.main()
