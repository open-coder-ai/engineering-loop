"""W3-10: the hook counts each refusal by rule id for its session, with no command text; the gate refuses an agent's
edit of the retro ledger (retro_counts.py's file) and lets the script write it."""
import json
import os
import subprocess
import sys

from helpers import SCRIPTS, write
from test_gate_named_records import Round3

sys.path.insert(0, SCRIPTS)
import gate_seen  # noqa: E402
import loop_paths  # noqa: E402

SECRET_WORD = "zq-marker-7731"
RETRO = os.path.join(SCRIPTS, "retro_counts.py")


class RuleIds(Round3):
    """gate_seen.rule_ids reads only the fixed label of a refusal line."""

    def test_a_label_gives_its_id_and_a_command_gives_other(self):
        reason = ("Engineering loop: refused.\n- protected record: this command names x\n- tests locked: a.py changed\n"
                  f"- {SECRET_WORD} --token=abc: a command's own words\n- commit message line 3: rule: no")
        self.assertEqual(gate_seen.rule_ids(reason), ["protected record", "tests locked", "other", "commit message"])
        self.assertEqual(gate_seen.rule_ids("Engineering loop: refused. No bullet."), [])


class DenyCount(Round3):
    """The record in hook-seen.json after calls that are refused and calls that are allowed."""

    def setUp(self):
        super().setUp()
        os.unlink(os.path.join(self.home, "hook-seen.json"))
        self.env = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}

    def call(self, command, session="sess-1"):
        """Send one Bash call with a session id to the hook; return its stdout."""
        payload = {"session_id": session, "cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": command}}
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"], capture_output=True,
                              text=True, input=json.dumps(payload), env=self.environment(self.env), check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def seen(self):
        """Return the note's text and this repo's entry."""
        path = os.path.join(self.home, "hook-seen.json")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        return text, json.loads(text)["repos"][loop_paths.production_root(self.repo)]

    def test_a_deny_raises_the_count_of_its_rule_and_an_allow_does_not(self):
        self.assertEqual(self.call("git status"), "")
        _, entry = self.seen()
        self.assertNotIn(gate_seen.DENIES, entry["sessions"]["sess-1"])
        command = f"rm {self.record}"
        for number in (1, 2):
            self.assertIn("refused", self.call(command))
            _, entry = self.seen()
            self.assertEqual(entry["sessions"]["sess-1"][gate_seen.DENIES], {"driver record": number})
        self.assertEqual(self.call("git log"), "")
        _, entry = self.seen()
        self.assertEqual(entry["sessions"]["sess-1"][gate_seen.DENIES], {"driver record": 2})
        self.assertEqual(entry["sessions"]["sess-1"]["calls"], 4)  # a refusal is one call, not two
        self.assertEqual(entry["calls"], 4)

    def test_the_count_is_by_session(self):
        self.call(f"rm {self.record}", "a")
        self.call(f"rm {self.record}", "b")
        self.call(f"rm {self.record}", "b")
        _, entry = self.seen()
        self.assertEqual([entry["sessions"][name][gate_seen.DENIES] for name in ("a", "b")],
                         [{"driver record": 1}, {"driver record": 2}])

    def test_the_record_holds_no_command_text(self):
        self.call(f"rm {self.record} {SECRET_WORD} --token=hunter2 /private/{SECRET_WORD}/notes.txt")
        text, entry = self.seen()
        for word in (SECRET_WORD, "hunter2", "/private", "notes.txt", "rm ", self.record):
            self.assertNotIn(word, text)
        self.assertEqual(set(entry["sessions"]["sess-1"][gate_seen.DENIES]), {"driver record"})

    def test_a_refusal_with_no_session_id_is_not_counted_by_session(self):
        self.call(f"rm {self.record}", session=None)
        _, entry = self.seen()
        self.assertNotIn(gate_seen.DENIES, json.dumps(entry))


class Ledger(Round3):
    """The retro ledger in the specs repo: an agent does not edit it, the script does."""

    def setUp(self):
        super().setUp()
        self.ledger = os.path.join(self.specs, self.name, "retro-ledger.json")
        write(os.path.dirname(self.ledger), "retro-ledger.json", '{"entries": []}\n')

    def file_tool(self, tool, path):
        """Return the hook's answer to a file-tool call."""
        payload = {"session_id": "s", "cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": {"file_path": path, "content": "x"}}
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"], capture_output=True,
                              text=True, input=json.dumps(payload), env=self.environment(), check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout.strip() else ""

    def test_a_file_tool_write_is_refused(self):
        for tool in ("Write", "Edit", "MultiEdit"):
            found = self.file_tool(tool, self.ledger)
            self.assertIn("retro ledger", found, tool)
        self.assertEqual(self.file_tool("Write", os.path.join(self.repo, "notes.txt")), "")

    def test_a_shell_write_or_removal_is_refused(self):
        for command in (f"echo x > {self.ledger}", f"rm {self.ledger}", f"sed -i s/proposed/applied/ {self.ledger}",
                        f"mv {self.ledger} {self.ledger}.old", f"cp /dev/stdin {self.ledger}",
                        f"python3 -c \"open('{self.ledger}', 'w').write('x')\""):
            self.denied(command, "retro ledger")

    def test_the_script_and_a_read_are_not_refused(self):
        runs = os.path.join(self.specs, self.name)
        for command in (f"python3 {RETRO} {runs} --ledger {self.ledger}", f"cat {self.ledger}",
                        f"grep proposed {self.ledger}", f"python3 {RETRO} {runs} --ledger {self.ledger} --threshold 2",
                        f"python3 {RETRO} --help"):
            self.silent(command)

    def test_the_retro_skill_command_and_ordinary_neighbours_are_not_refused(self):
        folder = os.path.join(self.specs, self.name)
        skill = (f'python3 "${{CLAUDE_PLUGIN_ROOT}}/scripts/retro_counts.py" {folder} '
                 f"--ledger {folder}/retro-ledger.json")
        notes = os.path.join(self.repo, "notes.txt")
        for command in (skill, f"{skill} | tee {notes}", f"{skill} > {notes}", f"{skill} && rm -f {notes}",
                        f"cd {folder} && python3 {RETRO} . --ledger retro-ledger.json",
                        f"cp {self.ledger} {notes}", f"diff {self.ledger} {notes}"):
            self.silent(command, env={**self.env, "CLAUDE_PLUGIN_ROOT": os.path.dirname(SCRIPTS)})

    def test_a_file_of_that_name_outside_a_specs_repo_is_not_protected(self):
        self.silent(f"echo x > {os.path.join(self.repo, 'retro-ledger.json')}")
        self.assertEqual(self.file_tool("Write", os.path.join(self.repo, "retro-ledger.json")), "")
