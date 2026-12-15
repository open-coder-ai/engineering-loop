"""Review 3 (Astra) findings 5, 6, 8, 11 and 13: launcher modes and dollars, probe debits, saves, lock promotion."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODELS, SCRIPTS

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import project_run  # noqa: E402

REPORT = json.dumps({"type": "result", "total_cost_usd": 0.42, "usage": {"input_tokens": 10, "output_tokens": 5}})


def folder(test):
    """Return a fresh folder removed after the test."""
    path = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, path, True)
    return path


def launch(test, command, permissions="strict", usd_cap=None):
    """Run run_session with a stand-in process; return (status, the mocked Popen)."""
    where = folder(test)
    ctx = {"agent": "claude", "commands": ["git status"], "agent_command": command, "specs": where,
           "sessions_dir": where, "production": where,
           "cfg": {"hours": 1.0, "permissions": permissions, "usd_cap": usd_cap,
                   "session_limits": {"turns": None, "usd": None},
                   "limits": {"hours": None, "sessions": None, "tokens": None}}}
    status = {"models": MODELS, "totals": {"sessions": 0, "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0, "tokens": None,
                         "started_at": project_run.now()}, "session": None, "items": {}}
    entry = {"elapsed": 0.0}
    status["items"]["W001"] = entry
    with mock.patch.object(project_run.subprocess, "Popen", return_value=mock.Mock(pid=1)) as popen, \
            mock.patch.object(project_run, "wait_leader"), mock.patch.object(project_run, "end_group"), \
            mock.patch.object(project_run, "save"), mock.patch.object(project_run, "check_state"), \
            mock.patch.object(project_run, "check_plugin"), mock.patch.object(project_run, "join_job"):
        project_run.run_session(ctx, status, "p", entry)
    return status, popen


class CustomLauncherMode(unittest.TestCase):
    """Finding 6: a custom command is recorded strict only when it takes the mode; else strict is refused."""

    def test_probe_c_a_strict_custom_command_receives_the_mode_word(self):
        argv = project_run.session_argv("claude", "hello", ["git status"], override="example-agent __MODE__",
                                        permissions="strict")
        self.assertEqual(argv, ["example-agent", "dontAsk"])

    def test_strict_is_refused_for_a_custom_command_that_takes_no_mode(self):
        with self.assertRaises(project_run.Refused) as caught:
            project_run.session_argv("claude", "hello", ["git status"], override="example-agent __PROMPT__")
        self.assertIn("__MODE__", str(caught.exception))
        with self.assertRaises(project_run.Refused):
            launch(self, "example-agent __PROMPT__")

    def test_auto_without_the_mode_word_runs_but_is_recorded_as_unset(self):
        status, popen = launch(self, "example-agent __PROMPT__", "auto")
        self.assertEqual(popen.call_args[0][0], ["example-agent", "p"])
        self.assertEqual(status["items"]["W001"]["session_modes"], [project_run.UNSET])
        self.assertEqual(status["totals"]["modes"], {project_run.UNSET: 1})

    def test_the_default_launcher_and_a_mode_taking_command_record_the_mode_set(self):
        for mode, word in (("strict", "dontAsk"), ("auto", "auto")):
            self.assertEqual(project_run.launch_mode("claude", None, mode), mode)
            argv = project_run.session_argv("claude", "p", ["git status"], permissions=mode)
            self.assertEqual(argv[argv.index("--permission-mode") + 1], word)
            status, popen = launch(self, "example-agent __PROMPT__ __MODE__", mode)
            self.assertEqual(popen.call_args[0][0], ["example-agent", "p", word])
            self.assertEqual(status["items"]["W001"]["session_modes"], [mode])


class CustomLauncherDollars(unittest.TestCase):
    """Finding 11: a project dollar cap a custom command cannot carry is refused, for the probe and an item."""

    def test_probe_g_the_probe_gets_the_project_cap(self):
        found = {"session_limits": {"turns": None, "usd": None}, "usd_cap": 5.0}
        self.assertEqual(preflight.probe_limits({"agent_command": "example-agent"}, found),
                         {"turns": None, "usd": 5.0})
        with self.assertRaises(project_run.Refused) as caught:
            project_run.session_argv("claude", "p", ["git status"], "example-agent __PROMPT__ __MODE__",
                                     preflight.probe_limits({"agent_command": "example-agent"}, found))
        self.assertIn("usd cap", str(caught.exception))

    def test_an_item_session_is_refused_before_it_starts(self):
        with self.assertRaises(project_run.Refused):
            launch(self, "example-agent __PROMPT__ __MODE__", usd_cap=5.0)
        status, popen = launch(self, "example-agent __PROMPT__ __MODE__")  # no cap: it runs
        self.assertEqual(popen.call_count, 1)


class Saved(unittest.TestCase):
    """Findings 8 and 13: what the driver wrote is whole after a crash at any step, and is never read as a hand edit."""

    def setUp(self):
        where = folder(self)
        self.ctx = {"status": os.path.join(where, "status.json"), "status_md": os.path.join(where, "status.md"),
                    "state": os.path.join(where, "state.json"), "sessions_dir": os.path.join(where, "sessions")}
        os.makedirs(self.ctx["sessions_dir"])
        self.status = {"models": MODELS, "project": "demo", "branch": "project/demo", "approval": "a" * 64, "stopped": None,
                       "session": None, "streak": 0, "plugin_sha256": "b" * 64, "delivered_tip": None,
                       "items": {"W001": {**project_run.new_item()}},
                       "totals": {"agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0,
                                  "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0,
                                  "started_at": project_run.now()}}
        project_run.save(self.ctx, self.status)

    def fresh(self):
        """Return the context a resume builds: the same paths, nothing held in memory."""
        return {key: value for key, value in self.ctx.items() if key not in ("written", "anchor")}

    def test_a_crash_after_counting_a_probe_keeps_its_debit_and_its_name(self):
        probe = os.path.join(self.ctx["sessions_dir"], "preflight-probe-1.out")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write(REPORT)
        real = os.replace

        def cut(source, target):
            """Replace files as usual, but end the process at the probe record's rename."""
            if source == probe:
                raise KeyboardInterrupt
            real(source, target)

        with mock.patch.object(project_run.os, "replace", side_effect=cut):
            with self.assertRaises(KeyboardInterrupt):
                project_run.count_probes(self.ctx, self.status)
        saved = project_run.load_status(self.fresh())
        self.assertEqual((saved["totals"]["probe_sessions"], saved["totals"]["usd"]), (1, 0.42))
        self.assertEqual(saved["totals"]["sessions"], 0)  # a probe never uses the item-session budget
        self.assertEqual(saved["probes_counted"], ["preflight-probe-1.out"])
        self.assertEqual(project_run.probe_totals(self.ctx, saved)["probe_sessions"], 1)  # not counted twice
        project_run.count_probes(self.fresh(), saved)  # resume: only renamed
        self.assertEqual((saved["totals"]["probe_sessions"], saved["totals"]["usd"]), (1, 0.42))
        self.assertEqual(os.listdir(self.ctx["sessions_dir"]), ["preflight-probe-1.counted"])

    def test_a_crash_between_the_two_status_files_completes_on_resume(self):
        self.status["items"]["W001"]["state"] = "running"
        real = project_run.write_atomic

        def cut(path, text):
            """Write status.json, then end the process before status.md."""
            if path == self.ctx["status_md"]:
                raise KeyboardInterrupt
            real(path, text)

        with mock.patch.object(project_run, "write_atomic", side_effect=cut):
            with self.assertRaises(KeyboardInterrupt):
                project_run.save(self.ctx, self.status)
        ctx = self.fresh()
        saved = project_run.load_status(ctx)
        self.assertEqual(saved["items"]["W001"]["state"], "running")
        with open(self.ctx["status_md"], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), project_run.render(saved))
        self.assertEqual(project_run.changed_state(ctx), [])
        self.assertNotIn("pending", project_run.read_json(self.ctx["state"]))

    def test_a_hand_edit_after_an_interrupted_save_still_stops(self):
        self.status["items"]["W001"]["state"] = "running"
        with mock.patch.object(project_run, "write_atomic", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                project_run.save(self.ctx, self.status)  # cut off before status.json: the old one stands
        edited = dict(self.status, items={"W001": {**self.status["items"]["W001"], "state": "merged"}})
        project_run.write_atomic(self.ctx["status"], json.dumps(edited, indent=2) + "\n")
        with self.assertRaises(project_run.StateChanged):
            project_run.load_status(self.fresh())


class PlainScriptPaths(unittest.TestCase):
    """Dry run 8 (strict): every script an item skill runs is allowed by its plain scripts/ path as well."""

    def test_each_script_the_item_skills_run_has_its_plain_path_rules(self):
        import re
        import test_headless_rules as headless
        rules = project_run.driver_rules("claude")
        root = os.path.dirname(SCRIPTS).replace("\\", "/")
        checked = set()
        for _, command in headless.skill_commands():
            found = re.search(r'"?([^" ]*/skills/[^/ ]+/\.\./\.\./scripts/([A-Za-z0-9_]+)\.py)"?', command)
            if not found or not headless.allowed(command, rules):
                continue  # a person's command (project_run.py start) is no item session's to run
            for plain in (f'"{root}/scripts/{found.group(2)}.py"', f"{root}/scripts/{found.group(2)}.py"):
                replayed = command.replace(found.group(0), plain)
                self.assertTrue(headless.allowed(replayed, rules), replayed)
            checked.add(found.group(2))
        self.assertIn("run_in_checkout", checked)
        self.assertGreater(len(checked), 10)


class LockPromotion(unittest.TestCase):
    """Finding 5: promotion reads only the item lock the delivery checks verified."""

    def setUp(self):
        self.spec = folder(self)
        self.lock = os.path.join(self.spec, "tests-lock.json")

    def test_a_lock_gone_after_the_checks_stops_instead_of_clearing_the_update(self):
        with open(self.lock, "w", encoding="utf-8") as handle:
            handle.write("{}")
        verified = project_run.spec_lock(self.spec)
        os.remove(self.lock)
        with self.assertRaises(project_run.Refused):
            project_run.add_to_project_lock({}, self.spec, "001-demo", verified)

    def test_a_lock_changed_or_added_after_the_checks_stops(self):
        with open(self.lock, "w", encoding="utf-8") as handle:
            handle.write('{"files": {}}')
        for verified in (project_run.sha256(__file__), project_run.ABSENT):
            with self.assertRaises(project_run.Refused):
                project_run.add_to_project_lock({}, self.spec, "001-demo", verified)

    def test_no_lock_verified_and_none_there_promotes_nothing(self):
        self.assertEqual(project_run.spec_lock(self.spec), project_run.ABSENT)
        with mock.patch.object(project_run, "run_command") as ran:
            self.assertIsNone(project_run.add_to_project_lock({}, self.spec, "001-demo", project_run.ABSENT))
        ran.assert_not_called()


if __name__ == "__main__":
    unittest.main()
