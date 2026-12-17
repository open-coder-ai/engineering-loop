"""B2: a person's step (approve, accept, unpark) from inside the agent app, allowed at the app's own permission prompt.

The plugin's hook answers ask for the step and records a one-use grant for its exact command line; the step runs in an
agent's shell only on a fresh, unused grant that names its own command line; no session writes the grant file.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, own_scripts, run_script
import test_check_backlog
import test_project_unpark

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import person_step_lock  # noqa: E402
from helpers import person_only  # noqa: E402

MODES_THAT_ASK = ("auto", "default", "acceptEdits", "plan")
MODES_WITHOUT_PROMPT = ("bypassPermissions", "dontAsk", None, "")
AGENT = test_project_unpark.AGENT
SESSION = os.environ.get("CLAUDE_CODE_SESSION_ID", "s-1")  # the id a step's own shell reads; the grant's must match
AGENT_IN_SESSION = {**AGENT, person_step.SESSION_ENV: SESSION}  # an agent's shell that names its own session


class Hook(unittest.TestCase):
    """The hook sends a step to the person's prompt only where a prompt is assured, and never allows it itself."""

    def setUp(self):
        """Give the hook its own loop folder and a plain working folder."""
        home, work = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(work.cleanup)
        self.home, self.work = home.name, os.path.realpath(work.name)
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": ""}

    def answer(self, command, mode="auto", tool="Bash", tool_input=None, session="s-1"):
        """Send a pre-tool hook event and return the parsed answer, or None when the hook is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.work, "session_id": session,
                   "tool_use_id": "toolu_1", "tool_input": tool_input or {"command": own_scripts(command)}}
        if mode is not None:
            payload["permission_mode"] = mode
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def grant(self):
        """Return the newest unused per-line grant record on disk, or None."""
        folder = os.path.join(self.home, person_step.GRANT_DIR)
        records = [person_step.read_grant(os.path.join(folder, name))[1]
                   for name in (os.listdir(folder) if os.path.isdir(folder) else [])
                   if name.endswith(".json") and not name.endswith(".used.json")]
        return max((record for record in records if record), key=lambda record: record["granted_at"], default=None)

    def test_each_step_asks_in_auto_and_default_and_records_a_grant(self):
        for command, step in (("python3 ../scripts/project_run.py unpark --item W002 --repo .", "unpark"),
                              ("python3 project_run.py accept --repo .", "accept"),
                              ("python check_backlog.py approve demo --by Dev", "approve"),
                              ("sudo -u me python3 project_run.py unpark --item W002", "unpark"),
                              ("bash -c 'python3 project_run.py unpark --item W002'", "unpark"),
                              ("python3 project_run.py clear-session --item W002 --repo .", "clear-session"),
                              ("python3 project_run.py resume --lift-stop --repo .", "resume"),
                              ("python3 project_run.py resume --repo . --lift-stop", "resume"),
                              ("python3 project_run.py resume --approval abcdef123456 --repo .", "resume"),
                              ("python3 project_run.py resume --repo . --approval=abcdef123456", "resume")):
            for mode in MODES_THAT_ASK:
                said = self.answer(command, mode)
                self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "ask", (command, mode))
                self.assertIn(f"a person's step ({'check_backlog.py' if step == 'approve' else 'project_run.py'} "
                              f"{step})", said["permissionDecisionReason"])
                record = self.grant()
                self.assertEqual((record["tool_use_id"], record["session_id"]), ("toolu_1", "s-1"))
                self.assertTrue(record["step"].endswith(step))
                self.assertLess(time.time() - record["granted_at"], 60)

    def test_the_prompt_names_the_item(self):
        said = self.answer("python3 project_run.py unpark --item W007 --repo prod")
        self.assertIn("parked item W007 in repo prod", said["permissionDecisionReason"])

    def test_the_prompt_names_the_launch_cleared_and_the_stop_lifted(self):
        said = self.answer("python3 project_run.py clear-session --item W007 --repo prod")
        self.assertIn("left for item W007 in repo prod", said["permissionDecisionReason"])
        said = self.answer("python3 project_run.py resume --lift-stop --repo prod")
        self.assertIn("lift the stop that waits on you in repo prod", said["permissionDecisionReason"])
        said = self.answer("python3 project_run.py resume --approval abcdef123456 --repo prod")
        self.assertIn("re-pin the run of repo prod", said["permissionDecisionReason"])
        self.assertNotIn("lift the stop", said["permissionDecisionReason"])

    def test_amend_asks_in_every_mode_that_asks_and_records_a_grant_for_its_exact_line(self):
        for command in ("python3 project_run.py amend --split release-1 --repo .",
                        "python3 ../scripts/project_run.py amend --repo . --split=release-1"):
            for mode in MODES_THAT_ASK:
                said = self.answer(command, mode)
                self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "ask", (command, mode))
                self.assertIn("a person's step (project_run.py amend)", said["permissionDecisionReason"])
                self.assertTrue(self.grant()["step"].endswith("amend"))

    def test_the_prompt_names_the_split_amend_opens_an_amendment_of(self):
        said = self.answer("python3 project_run.py amend --split release-1 --repo prod")
        self.assertIn("open an amendment of the approved split release-1 in repo prod", said["permissionDecisionReason"])

    def test_amend_is_denied_where_no_prompt_is_assured_and_is_no_step_for_project_step(self):
        for mode in MODES_WITHOUT_PROMPT:
            said = self.answer("python3 project_run.py amend --split release-1", mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)
        self.assertIsNone(self.grant())
        self.assertIsNone(self.answer("python3 project_step.py amend --split release-1"))

    def test_a_mode_without_a_prompt_is_denied_and_no_grant_is_written(self):
        for mode in MODES_WITHOUT_PROMPT:
            said = self.answer("python3 project_run.py unpark --item W002", mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)
            self.assertIn("no prompt is assured", said["permissionDecisionReason"])
            self.assertIsNone(self.grant())

    def test_the_hook_never_answers_allow(self):
        commands = ("python3 project_run.py unpark --item W002", "python3 project_run.py accept",
                    "python3 check_backlog.py approve demo --by Dev", "python3 project_run.py status", "echo hi")
        for command in commands:
            for mode in (*MODES_THAT_ASK, *MODES_WITHOUT_PROMPT):
                said = self.answer(command, mode) or {}
                self.assertNotEqual(said.get("permissionDecision"), "allow", (command, mode))
                self.assertNotEqual((said.get("hookSpecificOutput") or {}).get("permissionDecision"), "allow")

    def test_the_module_form_is_no_way_to_the_prompt(self):
        """`-m name` runs whatever module of that name the folder holds: not the plugin's own file, so it is refused."""
        said = self.answer("python3 -m check_backlog approve demo --by Dev")
        self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("look-alike", said["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.grant())

    def test_what_is_no_step_is_left_alone(self):
        for command in ("python3 project_run.py status", "python3 check_backlog.py check demo", "echo unpark",
                        "python3 project_run.py resume --repo .", "python3 project_run.py resume",
                        "python3 project_step.py resume --repo .",
                        "python3 project_step.py resume --approval abcdef123456 --repo .",
                        "python3 -c 'print(1)' project_run.py unpark", "grep project_run.py unpark notes.md"):
            self.assertIsNone(self.answer(command), command)
        self.assertIsNone(self.grant())

    def test_a_step_whose_words_the_shell_still_changes_or_two_steps_are_refused(self):
        for command in ("python3 project_run.py unpark --item $ITEM", "python3 project_run.py unpark --item `x`",
                        "python3 project_run.py accept && python3 project_run.py unpark --item W002"):
            said = self.answer(command)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", command)
        self.assertIsNone(self.grant())

    def test_a_sessions_write_to_the_grant_file_is_refused(self):
        grant = os.path.join(self.home, person_step.GRANT_NAME)
        used = os.path.join(self.home, person_step.USED_NAME)
        for command in (f"echo '{{}}' > {grant}", f"cp /etc/hostname {grant}", f"rm {used}", f"mv x {grant}",
                        f"python3 -c \"open('{grant}', 'w').write('{{}}')\"", f"tee {grant} < x"):
            said = self.answer(command)
            self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "deny", command)
            self.assertIn("person-step-grant", said["permissionDecisionReason"])
        for tool, key in (("Write", "file_path"), ("Edit", "file_path")):
            said = self.answer("", tool=tool, tool_input={key: grant, "content": "{}"})
            self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "deny", tool)


    def test_ship_and_reopen_are_a_persons_steps_and_the_prompt_names_the_split(self):
        for command, needle in (("python3 loop_features.py ship release-1 --repo prod",
                                 "the final pull request of split release-1"),
                                ("python3 project_step.py reopen --split release-1 --repo prod",
                                 "reopen the finished split release-1 in repo prod"),
                                ("python3 ../scripts/project_step.py reopen --split r2", "split r2 in repo .")):
            for mode in MODES_THAT_ASK:
                said = self.answer(command, mode)
                self.assertEqual(said and said["hookSpecificOutput"]["permissionDecision"], "ask", (command, mode))
                self.assertIn(needle, said["permissionDecisionReason"])
            self.assertIn(self.grant()["step"].split()[-1], ("ship", "reopen"))
        for mode in MODES_WITHOUT_PROMPT:
            said = self.answer("python3 loop_features.py ship release-1", mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)

    def test_the_other_commands_of_those_scripts_are_no_step(self):
        for command in ("python3 loop_features.py add --name csv-export", "python3 loop_features.py list --open",
                        "python3 loop_features.py migrate", "python3 project_step.py run --feature csv-export",
                        "python3 project_step.py finish --split release-1", "python3 project_step.py tip"):
            self.assertIsNone(self.answer(command), command)
        self.assertIsNone(self.grant())

    def test_the_prompt_names_the_feature_for_feature_flags(self):
        for word in ("unpark", "clear-session"):
            said = self.answer(f"python3 project_run.py {word} --feature csv-export --repo prod")
            self.assertIn("csv-export in repo prod", said["permissionDecisionReason"], word)

    def test_the_prompt_for_approve_lists_each_named_feature_and_the_file_to_read(self):
        said = self.answer("python3 check_backlog.py approve specs/demo/release-1 --features csv-export,login --by Dev")
        reason = said["permissionDecisionReason"]
        self.assertIn(os.path.join("specs/demo/release-1", "csv-export", "feature.md"), reason)
        self.assertIn(os.path.join("specs/demo/release-1", "login", "feature.md"), reason)
        self.assertIn("as Dev", reason)

    def test_a_payload_that_names_no_session_is_refused_and_no_grant_is_written(self):
        for session in (None, ""):
            said = self.answer("python3 project_run.py accept --repo .", session=session)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", session)
            self.assertIn("could not be written", said["permissionDecisionReason"])
            self.assertIn("names no session", said["permissionDecisionReason"])
        self.assertIsNone(self.grant())
        self.assertFalse(os.path.exists(os.path.join(self.home, person_step.GRANT_NAME)))

    def test_a_grant_is_one_file_in_the_folder_and_no_global_file_is_written(self):
        self.answer("python3 project_run.py accept --repo .")
        self.assertEqual(os.listdir(self.home), [person_step.GRANT_DIR])
        self.assertEqual(len(os.listdir(os.path.join(self.home, person_step.GRANT_DIR))), 1)

    def test_a_second_ask_from_one_session_leaves_one_live_grant(self):
        self.answer("python3 project_run.py unpark --item W002 --repo .")
        self.answer("python3 project_run.py unpark --item W003 --repo .")
        self.assertEqual(len(os.listdir(os.path.join(self.home, person_step.GRANT_DIR))), 1)
        self.assertEqual(self.grant()["line_sha256"], person_step.line_digest(
            "project_run.py", ["unpark", "--item", "W003", "--repo", "."], self.work))


class Unpark(test_project_unpark.Unpark):
    """unpark runs in an agent's shell only on a fresh, unused grant for its own command line."""

    WORDS = ["unpark", "--item", "W002", "--repo"]

    def give(self, words=None, age=0, folder=None, forged=False):
        """Record a grant as the hook does, for these words (default: this test's unpark), granted age seconds ago.

        forged: file it where this test's own line is looked for, so the grant found there is for another line.
        """
        with mock.patch.dict(os.environ, AGENT):
            record = person_step.write_grant("project_run.py", words or [*self.WORDS, self.repo], folder or os.getcwd(),
                                             "python3 project_run.py unpark", "toolu_1", SESSION)
            path = person_step.line_path(record["line_sha256"])
            record["granted_at"] -= age
            if forged:
                os.remove(path)
                path = person_step.line_path(person_step.line_digest("project_run.py", [*self.WORDS, self.repo],
                                                                     os.getcwd()))
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(record, handle)
            return record

    def refused(self, needle):
        """Run unpark in an agent's shell and show it is refused for the reason given, and the item stays parked."""
        code, out = self.unpark(AGENT_IN_SESSION)
        self.assertEqual(code, 2, out)
        self.assertIn("unpark is for a person's own terminal, or the app's permission prompt", out)
        self.assertIn(needle, out)
        self.resume()
        self.assertEqual(self.states()["W002"], "parked")

    @person_only
    def test_a_matching_fresh_grant_lets_unpark_run_in_an_agents_shell_once(self):
        record = self.give()
        code, out = self.unpark(AGENT_IN_SESSION)
        self.assertEqual(code, 0, out)
        self.assertIn("accepted W002's tests lock", out)
        with mock.patch.dict(os.environ, AGENT):
            self.assertFalse(os.path.exists(person_step.line_path(record["line_sha256"])))
            self.assertTrue(os.path.exists(person_step.line_path(record["line_sha256"], used=True)))
        self.resume()
        self.assertEqual(self.states()["W002"], "merged", self.status["items"]["W002"]["reason"])

    @person_only
    def test_a_used_grant_does_not_serve_again(self):
        self.give()
        self.assertEqual(self.unpark(AGENT_IN_SESSION)[0], 0)
        code, out = self.unpark(AGENT_IN_SESSION)  # refused on the grant, before the item's state is read
        self.assertEqual(code, 2, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)

    @person_only
    def test_a_missing_grant_refuses(self):
        self.refused("no grant from the app's permission prompt is waiting")

    @person_only
    def test_a_stale_grant_refuses(self):
        self.give(age=person_step.GRANT_SECONDS + 1)
        self.refused("not from the last 10 minutes")

    @person_only
    def test_a_grant_for_another_command_line_refuses_and_stays(self):
        record = self.give(words=["unpark", "--item", "W003", "--repo", self.repo], forged=True)
        self.refused("the waiting grant is for another command line")
        with mock.patch.dict(os.environ, AGENT):
            self.assertTrue(os.path.exists(person_step.line_path(
                person_step.line_digest("project_run.py", [*self.WORDS, self.repo], os.getcwd()))))

    @person_only
    def test_a_grant_for_another_folder_refuses(self):
        self.give(folder=self.repo, forged=True)
        self.refused("the waiting grant is for another command line")


class Approve(test_check_backlog.Approval):
    """approve runs in an agent's shell only on the person's grant for its own command line."""

    def test_a_grant_lets_approve_run_in_an_agents_shell_and_without_one_it_refuses(self):
        folder = self.build()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = {**test_check_backlog.PERSON, "CLAUDECODE": "1", "ENGINEERING_LOOP_HOME": home.name,
               person_step.SESSION_ENV: SESSION}
        code, out = self.approve(folder, env=env)
        self.assertEqual(code, 1, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)
        with mock.patch.dict(os.environ, env):
            person_step.write_grant("check_backlog.py", ["approve", folder, "--by", "Dev"], os.getcwd(), "x", "t",
                                    SESSION)
        code, out = self.approve(folder, env=env)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(folder, "approval.json")))
        os.remove(os.path.join(folder, "approval.json"))
        code, out = self.approve(folder, env=env)
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))


class Accept(unittest.TestCase):
    """accept in an agent's shell refuses with no grant and names the prompt; the grant check comes first."""

    def test_accept_without_a_grant_names_the_prompt(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        out = io.StringIO()
        import project_run  # noqa: E402 - after the path is set
        with mock.patch.dict(os.environ, {**AGENT, "ENGINEERING_LOOP_HOME": home.name}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = project_run.main(["accept", "--repo", home.name])
        self.assertEqual(code, 2, out.getvalue())
        self.assertIn("Choose Allow".lower(), out.getvalue().lower())


class LineGrants(unittest.TestCase):
    """P3a: one grant file per command line, one live grant per session, valid only for the session that asked."""

    WORDS = ["unpark", "--item", "W002", "--repo", "."]

    def setUp(self):
        """Give each test its own loop folder and turn per-line grants on."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.work = os.path.realpath(home.name)
        for patch in (mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}),
                      mock.patch.object(person_step, "LINE_GRANTS", True, create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def give(self, item="W002", session="s-1", script="project_run.py"):
        """Record a grant as the hook does, for unpark of this item, asked by this session."""
        words = ["unpark", "--item", item, "--repo", "."]
        return person_step.write_grant(script, words, self.work, "x", "toolu_" + item, session)

    def use(self, item="W002", session="s-1", script="project_run.py"):
        """Use the grant from a shell whose session id is this one (None: a shell that cannot read its own)."""
        words = ["unpark", "--item", item, "--repo", "."]
        env = {} if session is None else {person_step.SESSION_ENV: session}
        return person_step.use_grant(script, words, self.work, environ=env)

    def files(self):
        """Return the names in the per-line folder."""
        return sorted(os.listdir(os.path.join(self.home, person_step.GRANT_DIR)))

    def test_two_sessions_each_hold_a_grant_at_once(self):
        self.give("W002", "s-1")
        self.give("W003", "s-2")
        self.assertEqual(len(self.files()), 2)
        self.assertIsNone(self.use("W003", "s-2"))
        self.assertIsNone(self.use("W002", "s-1"))

    def test_a_grant_is_one_file_named_by_its_line_and_used_once(self):
        record = self.give()
        self.assertEqual(self.files(), [record["line_sha256"][:32] + ".json"])
        self.assertFalse(os.path.exists(os.path.join(self.home, person_step.GRANT_NAME)))
        self.assertIsNone(self.use())
        self.assertEqual(self.files(), [record["line_sha256"][:32] + ".used.json"])
        self.assertIn("no grant from the app's permission prompt is waiting", self.use())

    def test_a_session_asking_again_deletes_its_earlier_unused_grant_and_no_one_elses(self):
        self.give("W002", "s-1")
        self.give("W003", "s-2")
        self.give("W004", "s-1")
        self.assertIn("no grant from the app's permission prompt is waiting", self.use("W002", "s-1"))
        self.assertIsNone(self.use("W003", "s-2"))
        self.assertIsNone(self.use("W004", "s-1"))

    def test_asking_again_for_the_same_line_keeps_one_file(self):
        self.give("W002", "s-1")
        self.give("W002", "s-1")
        self.assertEqual(len(self.files()), 1)

    def test_a_used_grant_is_not_deleted_by_the_next_ask(self):
        self.give("W002", "s-1")
        self.assertIsNone(self.use("W002", "s-1"))
        self.give("W003", "s-1")
        self.assertEqual(len(self.files()), 2)

    def test_another_sessions_grant_is_refused_and_stays(self):
        self.give("W002", "s-1")
        self.assertIn("another session", self.use("W002", "s-2"))
        self.assertEqual(len(self.files()), 1)
        self.assertIsNone(self.use("W002", "s-1"))

    def test_a_shell_that_cannot_name_its_session_is_refused(self):
        self.give()
        self.assertIn("another session", self.use(session=None))
        self.assertEqual(len(self.files()), 1)

    def test_a_grant_for_a_session_the_hook_could_not_name_is_not_written(self):
        for session in ("", None):
            with self.assertRaises(OSError):
                person_step.write_grant("project_run.py", self.WORDS, self.work, "x", "t", session)
        self.assertFalse(os.path.exists(os.path.join(self.home, person_step.GRANT_DIR)))

    def test_a_stale_or_forged_line_file_is_refused(self):
        record = self.give()
        path = os.path.join(self.home, person_step.GRANT_DIR, record["line_sha256"][:32] + ".json")
        for change, needle in (({"granted_at": time.time() - person_step.GRANT_SECONDS - 1}, "not from the last"),
                               ({"line_sha256": "0" * 64}, "another command line")):
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({**record, **change}, handle)
            self.assertIn(needle, self.use())
            self.assertTrue(os.path.exists(path))

    def test_a_grant_is_not_written_while_the_folder_is_locked_and_a_stale_lock_is_taken_over(self):
        folder = os.path.join(self.home, person_step.GRANT_DIR)
        os.makedirs(folder)
        lock = os.path.join(folder, person_step.LOCK_NAME)
        with open(lock, "w", encoding="utf-8"):
            pass
        with mock.patch.object(person_step_lock, "LOCK_TRIES", 3), mock.patch.object(person_step_lock, "LOCK_WAIT", 0):
            with self.assertRaises(person_step.GrantError):
                self.give()
            self.assertEqual(self.files(), [person_step.LOCK_NAME])
            old = time.time() - person_step.LOCK_STALE - 5
            os.utime(lock, (old, old))
            record = self.give()
        self.assertEqual(self.files(), [record["line_sha256"][:32] + ".json"])  # the lock is gone with the write

    def test_only_the_holder_of_the_takeover_file_removes_a_stale_lock_and_never_a_fresh_one(self):
        folder = os.path.join(self.home, person_step.GRANT_DIR)
        os.makedirs(folder)
        lock = os.path.join(folder, person_step.LOCK_NAME)
        with open(lock, "w", encoding="utf-8"):
            pass
        person_step.take_over(lock)  # a fresh lock another waiter just made is respected
        self.assertTrue(os.path.exists(lock))
        old = time.time() - person_step.LOCK_STALE - 5
        os.utime(lock, (old, old))
        with open(lock + ".takeover", "w", encoding="utf-8"):
            pass
        person_step.take_over(lock)  # another waiter holds the takeover: this one removes nothing
        self.assertTrue(os.path.exists(lock))
        os.remove(lock + ".takeover")
        person_step.take_over(lock)
        self.assertFalse(os.path.exists(lock))
        self.assertFalse(os.path.exists(lock + ".takeover"))

    def test_a_fresh_takeover_file_moved_aside_by_mistake_is_put_back(self):
        folder = os.path.join(self.home, person_step.GRANT_DIR)
        os.makedirs(folder)
        lock = os.path.join(folder, person_step.LOCK_NAME)
        mutex = lock + ".takeover"
        with open(mutex, "w", encoding="utf-8"):
            pass  # a waiter made it just now; the looker below saw an older one, and renames this one aside
        with mock.patch.object(person_step_lock, "stale", side_effect=[True, False]):
            person_step.take_over(lock)
        self.assertTrue(os.path.exists(mutex))
        self.assertEqual(os.listdir(folder), [person_step.LOCK_NAME + ".takeover"])

    def test_processes_that_find_a_stale_lock_together_never_hold_it_together(self):
        folder = os.path.join(self.home, person_step.GRANT_DIR)
        log = os.path.join(self.home, "held.log")
        code = ("import os, sys, time\nsys.path.insert(0, sys.argv[1])\nimport person_step\n"
                "with person_step.grants_locked():\n"
                "    with open(sys.argv[2], 'a') as out:\n        out.write('in\\n')\n"
                "    time.sleep(0.03)\n"
                "    with open(sys.argv[2], 'a') as out:\n        out.write('out\\n')\n")
        for _ in range(6):  # a lock whose holder is gone, found by many waiters in one moment
            os.makedirs(folder, exist_ok=True)
            lock = os.path.join(folder, person_step.LOCK_NAME)
            with open(lock, "w", encoding="utf-8"):
                pass
            old = time.time() - person_step.LOCK_STALE - 5
            os.utime(lock, (old, old))
            open(log, "w", encoding="utf-8").close()
            env = {**os.environ, "ENGINEERING_LOOP_HOME": self.home}
            procs = [subprocess.Popen([sys.executable, "-c", code, SCRIPTS, log], env=env) for _ in range(8)]
            codes = [proc.wait() for proc in procs]  # a process starved past the lock's tries fails closed (exit 1)
            with open(log, encoding="utf-8") as handle:
                self.assertEqual(handle.read().split(), ["in", "out"] * codes.count(0))
            self.assertTrue(set(codes) <= {0, 1}, codes)
            self.assertGreaterEqual(codes.count(0), 1, codes)

    def test_grants_asked_at_once_by_one_session_leave_one(self):
        import threading
        errors = []

        def ask(index):
            try:
                self.give(f"W{index:03d}", "s-1")
            except OSError as error:  # a call that waited too long fails closed
                errors.append(error)
        threads = [threading.Thread(target=ask, args=(index,)) for index in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(self.files()), 1)

    def test_the_global_grant_stays_readable_and_is_bound_where_both_ids_are_known(self):
        person_step.write_grant("project_run.py", self.WORDS, self.work, "x", "t", "s-1", line=False)
        self.assertEqual(os.listdir(self.home), [person_step.GRANT_NAME])
        with mock.patch.object(person_step, "LINE_GRANTS", False):
            self.assertIn("another session", self.use(session="s-2"))
            self.assertIsNone(self.use(session=None))  # best-effort for the old file: the shell's id is unknown

    def test_the_global_grant_is_not_read_when_line_grants_are_on(self):
        person_step.write_grant("project_run.py", self.WORDS, self.work, "x", "t", "s-1", line=False)
        for session in ("s-1", None):  # no fallback: a shell with no session id has no grant to use
            self.assertIn("no grant from the app's permission prompt is waiting", self.use(session=session))
        self.assertTrue(os.path.exists(os.path.join(self.home, person_step.GRANT_NAME)))
        self.assertFalse(os.path.exists(os.path.join(self.home, person_step.USED_NAME)))

    def test_line_grants_are_on_by_default(self):
        self.assertTrue(person_step.LINE_GRANTS)
        with mock.patch.object(person_step, "LINE_GRANTS", True):
            record = person_step.write_grant("project_run.py", self.WORDS, self.work, "x", "t", "s-1")
        self.assertEqual(self.files(), [record["line_sha256"][:32] + ".json"])

    def test_the_folder_is_not_written_or_read_until_the_gate_protects_it(self):
        with mock.patch.object(person_step, "LINE_GRANTS", False):
            person_step.write_grant("project_run.py", self.WORDS, self.work, "x", "t", "s-1")
            self.assertEqual(os.listdir(self.home), [person_step.GRANT_NAME])
        self.give("W005", "s-1")  # a file in the folder, as a session could plant one
        with mock.patch.object(person_step, "LINE_GRANTS", False):
            why = self.use("W005", "s-1")
        self.assertIn("another command line", why)  # only the global grant is read, and it is for another line
        os.remove(os.path.join(self.home, person_step.GRANT_NAME))
        with mock.patch.object(person_step, "LINE_GRANTS", False):
            self.assertIn("no grant from the app's permission prompt is waiting", self.use("W005", "s-1"))


def load_tests(loader, tests, pattern):
    """Run only the tests these classes define: the fixtures' own tests run in their own modules."""
    suite = unittest.TestSuite()
    for case in (Hook, Unpark, Approve, Accept, LineGrants):
        suite.addTests(case(name) for name in sorted(vars(case)) if name.startswith("test"))
    return suite

if __name__ == "__main__":
    unittest.main()
