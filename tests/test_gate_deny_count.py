"""W3-10: the hook counts each refusal by rule id for its session, with no command text; the gate refuses an agent's
edit of the retro ledger (retro_counts.py's file) and lets the script write it."""
import json
import os
import subprocess
import sys
import time
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_named_records import Round3

sys.path.insert(0, SCRIPTS)
import gate_seen  # noqa: E402
import loop_gate  # noqa: E402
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


class Counting(Round3):
    """The hook's note in the loop home, and calls to the hook with a session id."""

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


class DenyCount(Counting):
    """The record in hook-seen.json after calls that are refused and calls that are allowed."""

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


class Bounds(Counting):
    """The record stays small and a count never slows a refusal."""

    def test_a_busy_lock_skips_the_count_at_once(self):
        self.call("git status")
        lock = os.path.join(self.home, "hook-seen.json.lock")
        with open(lock, "w", encoding="ascii") as handle:
            handle.write("someone-else")
        started = time.monotonic()
        with mock.patch.dict(os.environ, self.environment(self.env)):
            loop_gate.mark_hook_seen(self.repo, "sess-1", denied=["driver record"])
        self.assertLess(time.monotonic() - started, 2)
        os.remove(lock)
        _, entry = self.seen()
        self.assertNotIn(gate_seen.DENIES, entry["sessions"]["sess-1"])

    def test_only_the_newest_fifty_sessions_are_kept(self):
        for number in range(60):
            self.call(f"rm {self.record}", f"s{number:02d}")
        _, entry = self.seen()
        self.assertEqual(len(entry["sessions"]), 50)
        self.assertIn("s59", entry["sessions"])  # the newest is kept
        self.assertEqual(entry["calls"], 60)  # the totals still count every call

    def test_a_session_id_over_64_characters_or_with_other_characters_is_not_kept(self):
        for name in ("x" * 65, "a b", "../up", "a/b", "ok-id_1.2:3"):
            self.call(f"rm {self.record}", name)
        _, entry = self.seen()
        self.assertEqual(list(entry["sessions"]), ["ok-id_1.2:3"])
        self.assertEqual(entry["calls"], 5)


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

    def test_git_forms_that_name_the_ledger_are_refused_and_the_same_on_other_files_pass(self):
        rel = os.path.join(self.name, "retro-ledger.json")
        other = os.path.join(self.name, "notes.md")
        write(os.path.dirname(self.ledger), "notes.md", "x\n")
        for form in ("checkout -- {}", "checkout HEAD -- {}", "restore {}", "restore --source=HEAD~1 {}",
                     "checkout-index -f -- {}", "apply --include={} change.diff", "apply --include {} change.diff"):
            self.denied(f"git -C {self.specs} " + form.format(rel), "retro ledger")
            self.denied(f"cd {self.specs} && git " + form.format(rel), "retro ledger")
            self.silent(f"git -C {self.specs} " + form.format(other))
        self.denied(f"cd {os.path.dirname(self.ledger)} && patch retro-ledger.json change.diff", "retro ledger")
        self.silent(f"cd {os.path.dirname(self.ledger)} && patch notes.md change.diff")
        self.silent(f"git -C {self.specs} status {rel}")

    def test_a_revert_that_names_no_file_but_covers_the_ledger_is_refused(self):
        folder = os.path.dirname(self.ledger)
        os.makedirs(os.path.join(self.specs, "other"), exist_ok=True)
        write(os.path.join(self.specs, "other"), "keep.md", "x\n")
        write(self.specs, "empty.txt", "x\n")
        base = f"git -C {self.specs} "
        for form in ("checkout HEAD -- .", "checkout -f", "checkout --force", "restore .", f"restore {self.name}",
                     f"restore {self.name}/", "restore --source=HEAD~1 -- .", "restore '*/retro-ledger.json'",
                     f"restore {self.name}/retro-led*", "restore --pathspec-from-file=paths.txt",
                     "checkout-index -a -f", f"checkout {self.name}"):
            self.denied(base + form, "retro ledger")
        for form in ("checkout HEAD~1 -- ':(glob)**'", "restore ':(glob)**'", "restore ':(top,glob)**'",
                     "restore ':(icase)RETRO-LEDGER.json'", "restore ':!other'", "checkout -- ':/'"):
            self.denied(base + form, "retro ledger")
        self.denied(f"cd {folder} && git restore .", "retro ledger")
        self.denied(f"cd {folder} && git checkout -- .", "retro ledger")
        for form in ("restore other", "restore other/keep.md", "restore empty.txt", "checkout -- other", "status",
                     "diff HEAD", "checkout -b side"):
            self.silent(base + form)
        self.silent("git restore ':(glob)**'", cwd=self.repo)  # magic in the production repo is not read
        self.silent("git restore notes.txt")  # elsewhere: the production repo
        self.silent("git checkout -f", cwd=self.repo)

    def test_clearing_an_agent_marker_for_a_person_step_is_refused_whatever_runs_it(self):
        step = f"python3 {RETRO} accept-ledger {self.ledger}"
        for command in (f"(sleep 1; echo 4) | env -u CLAUDECODE -u AI_AGENT -u CHOCK_AGENT_COMMIT script -qec '{step}' "
                        "/dev/null", f"env -i {step}", f"CLAUDECODE= {step}", f"unset CLAUDECODE; {step}",
                        f"env --unset=AI_AGENT {step}", f"AI_AGENT='' {step}", f"CHOCK_AGENT_COMMIT=0 {step}",
                        "env -u CLAUDECODE python3 project_run.py accept --repo .",
                        f"export CLAUDECODE=; bash -c '{step}'"):
            self.denied(command, "person step")
        for command in (f"env -u FOO python3 {RETRO} --help", "env -u CLAUDECODE python3 other.py",
                        f"CLAUDECODE=1 python3 {RETRO} --help", f"python3 {RETRO} --help", "unset FOO"):
            self.silent(command)

    def test_the_record_of_what_the_script_wrote_is_protected_in_the_loop_home(self):
        record = os.path.join(self.home, "retro-ledger-seen.json")
        write(self.home, "retro-ledger-seen.json", "{}\n")
        for command in (f"echo {{}} > {record}", f"rm {record}", f"cp /dev/stdin {record}"):
            self.denied(command, "retro-ledger-seen.json")
        self.assertIn("retro-ledger-seen.json", self.file_tool("Write", record))

    def test_the_record_of_the_accepted_close_review_rows_is_protected_in_the_loop_home(self):
        record = os.path.join(self.home, "close-review-accepted.json")
        write(self.home, "close-review-accepted.json", "{}\n")
        for command in (f"echo {{}} > {record}", f"rm {record}", f"cp /dev/stdin {record}",
                        "echo '{}' > $ENGINEERING_LOOP_HOME/close-review-accepted.json"):
            self.denied(command, "close-review-accepted.json")
        self.assertIn("close-review-accepted.json", self.file_tool("Write", record))

    def test_the_accept_record_is_protected_by_name_by_glob_and_through_a_hard_link(self):
        import gate_records
        record = os.path.join(self.home, "close-review-accepted.json")
        self.assertFalse(os.path.exists(record))
        self.denied(f"rm {self.home}/close-review-acc*", "close-review")  # a glob, with no file there to expand to
        write(self.home, "close-review-accepted.json", "{}\n")
        for word in ("close-review-accepted.json", "close-review-accepted.json.lock", "CLOSE-REVIEW-ACCEPTED.JSON"):
            self.assertTrue(gate_records.named(word, self.home), word)
        link = os.path.join(self.specs, "hard-accept.json")
        try:
            os.link(record, link)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"no hard links here: {error}")
        self.assertNotEqual(self.file_tool("Write", link), "")
        self.denied(f"echo {{}} > {link}", "refused")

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
