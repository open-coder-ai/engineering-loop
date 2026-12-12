"""Tests for the files and the environment only a step may touch: git's ref files, the per-item session markers and
the stop request in the loop's home, the loop home and specs variables of a step command, and the seen counts the
hook keeps by session."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_state_integrity import MARKER, StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_step_env  # noqa: E402

STEP = "project_step.py run"
REFS = "where git keeps its refs"
ENV = "a step reads its records from the session's own loop home"


class RefFiles(StateGateBase):
    """A direct write, delete or move of .git/refs/**, packed-refs or HEAD is refused; a read passes."""

    def setUp(self):
        super().setUp()
        self.git("branch", "project/alpha", "main")
        self.git("pack-refs", "--all")
        self.git("update-ref", "refs/heads/project/alpha", "HEAD")
        self.ref = os.path.join(self.repo, ".git", "refs", "heads", "project", "alpha")
        self.packed = os.path.join(self.repo, ".git", "packed-refs")

    def ref_refused(self, command, cwd=None):
        return any(REFS in str(item) and STEP in str(item) for item in self.refusals(command, cwd))

    def test_each_shell_write_delete_and_move_is_refused(self):
        for target in (self.ref, self.packed, ".git/refs/heads/project/alpha", ".git/packed-refs", ".git/HEAD",
                       ".GIT/refs/heads/project/new", ".git/refs/heads/loop/001-export"):
            for command in (f"echo abc > {target}", f"printf abc | tee {target}", f"cp other {target}",
                            f"mv other {target}", f"mv {target} other", f"rm {target}", f"rm -f {target}",
                            f"sed -i s/a/b/ {target}", f"truncate -s 0 {target}", f"dd of={target}",
                            f"python3 -c \"open('{target}', 'w').write('abc')\""):
                with self.subTest(command=command):
                    self.assertTrue(self.ref_refused(command), self.refusals(command))
        for command in ("rm -rf .git/refs", "rm -rf .git", "mv .git/refs elsewhere", "rm -r .git/refs/heads/project",
                        "cd .git && echo abc > refs/heads/project/alpha", "cd .git/refs/heads && rm project/alpha"):
            self.assertTrue(self.ref_refused(command), command)

    def test_a_read_of_the_ref_files_passes_and_so_does_a_write_beside_them(self):
        for command in (f"cat {self.ref}", "cat .git/packed-refs", "cp .git/packed-refs copy.txt", "ls .git/refs/heads",
                        "grep -r abc .git/refs", "echo x > refs/heads/project/alpha", "echo x > notes/HEAD",
                        "echo x > .git/info/exclude", "echo x > .github/refs", "rm -rf build", "git pack-refs --all"):
            self.assertFalse(self.ref_refused(command), command)

    def test_a_file_tool_call_on_a_ref_file_is_refused_and_one_beside_it_is_silent(self):
        for tool in ("Write", "Edit", "MultiEdit"):
            for target in (self.ref, self.packed, os.path.join(self.repo, ".git", "HEAD"),
                           os.path.join(self.repo, ".git", "refs", "heads", "project", "new")):
                answer = self.file_tool(tool, target) or {}
                self.assertIn(REFS, answer.get("permissionDecisionReason", ""), (tool, target))
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "refs", "heads", "project", "alpha")))
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "docs", "packed-refs")))

    def hook_bash(self, command, item=False):
        """Send a Bash pre-tool hook event through the real hook entry and return the refusal reason, else None."""
        payload = {"session_id": "s", "cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": command}}
        env = {**self.env, **({"ENGINEERING_LOOP_ITEM_SESSION": "1"} if item else {})}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return (json.loads(out) if out.strip() else {}).get("permissionDecisionReason")

    def test_a_write_or_delete_of_head_is_no_way_round_a_branch_switch_the_gate_refuses(self):
        """W2-31 assessment: no bypass. The control is a switch the gate really refuses; each form of the HEAD
        write is refused as well, through the hook entry, and HEAD is left as it was."""
        head = os.path.join(self.repo, ".git", "HEAD")
        with open(head) as handle:
            before = handle.read()
        self.assertIn("default-merge", self.hook_bash("git checkout main", item=True) or "")
        self.assertIn("default-merge", self.hook_bash("git switch main", item=True) or "")
        for command in ("rm .git/HEAD", "rm -f .git/HEAD", "echo 'ref: refs/heads/main' > .git/HEAD",
                        "printf 'ref: refs/heads/main' >> .git/HEAD", "cd .git && rm HEAD", "mv .git/HEAD gone"):
            for item in (False, True):
                self.assertIn(REFS, self.hook_bash(command, item) or "", (command, item))
        for tool in ("Write", "Edit"):
            self.assertIn(REFS, (self.file_tool(tool, head) or {}).get("permissionDecisionReason", ""), tool)
        with open(head) as handle:
            self.assertEqual(handle.read(), before)

    def test_a_branch_switch_the_gate_allows_and_a_read_of_head_stay_allowed(self):
        self.git("branch", "other", "main")
        for command in ("git checkout other", "git switch other", "git status", "git log -1", "cat .git/HEAD",
                        "git rev-parse --abbrev-ref HEAD", "grep ref .git/HEAD", "ls .git"):
            self.assertIsNone(self.hook_bash(command, item=True), command)

    def test_a_ref_file_of_a_repo_the_loop_does_not_know_is_not_judged(self):
        self.assertFalse(self.ref_refused("echo abc > /srv/other/.git/refs/heads/main"))


class HomeRecords(StateGateBase):
    """The session markers and the stop request in the loop's home are the driver's, as its hash record is."""

    def setUp(self):
        super().setUp()
        self.run_dir = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run")
        self.sessions = os.path.join(self.run_dir, "demo-abc-sessions")
        self.mark = os.path.join(self.sessions, "W001.session.json")
        self.stop = os.path.join(self.run_dir, "demo-abc.stop")
        write(self.sessions, "W001.session.json", "{}\n")
        write(self.run_dir, "demo-abc.stop", "t agent\n")
        write(self.sessions, "W001.out", "x\n")

    def test_each_shell_write_delete_and_move_of_a_marker_or_the_stop_request_is_refused_from_anywhere(self):
        for target in (self.mark, self.stop, os.path.join(self.sessions, "W002.session.json")):
            for command in (f"echo x > {target}", f"tee {target}", f"cp other {target}", f"mv other {target}",
                            f"mv {target} other", f"rm {target}", f"rm -f {target}", f"truncate -s 0 {target}",
                            f"sed -i s/a/b/ {target}", f"python3 -c \"import os; os.remove('{target}')\""):
                for cwd in (self.repo, self.spec):
                    with self.subTest(command=command, cwd=cwd):
                        self.assertTrue(self.state_refused(command, cwd), self.refusals(command, cwd))
        for command in (f"rm -rf {self.sessions}", f"rm -rf {self.run_dir}", f"mv {self.sessions} elsewhere"):
            self.assertTrue(self.state_refused(command), command)

    def test_a_read_and_a_write_beside_them_pass(self):
        for command in (f"cat {self.mark}", f"cat {self.stop}", f"cp {self.mark} copy.json", f"ls {self.sessions}",
                        f"echo x > {os.path.join(self.repo, 'W001.session.json')}",
                        f"echo x > {os.path.join(self.repo, 'demo-abc.stop')}",
                        f"rm {os.path.join(self.sessions, 'W001.out')}"):
            self.assertFalse(self.state_refused(command), command)
        # P5b: the driver lock is refused too (this list held a write to demo-abc.lock as one that passes)
        for name in ("demo-abc.lock", "demo-abc.lock.break"):
            self.assertTrue(self.state_refused(f"echo x > {os.path.join(self.run_dir, name)}"), name)

    def test_a_file_tool_call_on_a_marker_or_the_stop_request_is_refused(self):
        for tool in ("Write", "Edit"):
            for target in (self.mark, self.stop):
                answer = self.file_tool(tool, target) or {}
                self.assertIn(MARKER, answer.get("permissionDecisionReason", ""), (tool, target))
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "W001.session.json")))
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "demo-abc.stop")))


class SandboxRecord(StateGateBase):
    """dry-run-sandboxes.json in the loop's home is written by the person's own dry-run command only."""

    def setUp(self):
        super().setUp()
        self.record = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json")
        write(os.path.dirname(self.record), "dry-run-sandboxes.json", "{}\n")

    def record_refused(self, command, cwd=None):
        return any("dry-run-sandboxes.json" in str(item) for item in self.refusals(command, cwd))

    def test_each_write_delete_and_move_of_the_record_is_refused_from_anywhere(self):
        for command in (f"echo '{{}}' > {self.record}", f"tee {self.record}", f"cp other.json {self.record}",
                        f"mv other.json {self.record}", f"mv {self.record} other.json", f"rm {self.record}",
                        f"rm -f {self.record}", f"sed -i s/a/b/ {self.record}", f"truncate -s 0 {self.record}",
                        f"python3 -c \"open('{self.record}', 'w').write('{{}}')\""):
            for cwd in (self.repo, self.spec):
                with self.subTest(command=command, cwd=cwd):
                    self.assertTrue(self.record_refused(command, cwd), self.refusals(command, cwd))
        for tool in ("Write", "Edit"):
            answer = self.file_tool(tool, self.record) or {}
            self.assertIn("dry-run-sandboxes.json", answer.get("permissionDecisionReason", ""), tool)

    def test_a_read_a_same_named_file_elsewhere_and_the_dry_run_commands_pass(self):
        for command in (f"cat {self.record}", f"cp {self.record} copy.json",
                        f"echo x > {os.path.join(self.repo, 'dry-run-sandboxes.json')}",
                        "python3 scripts/dry_run.py start --sandbox ../sandbox", "python3 scripts/dry_run.py clean",
                        "python3 scripts/dry_run.py report --sandbox ../sandbox",
                        "python3 scripts/dry_run.py project --sandbox ../sandbox"):
            self.assertEqual(self.refusals(command), [], command)
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "dry-run-sandboxes.json")))


class StepEnvironment(StateGateBase):
    """A step or driver command may not name another loop home or specs repo than the session's own."""

    def env_refused(self, command):
        return any(ENV in str(item) for item in self.refusals(command))

    def test_each_form_that_sets_another_home_or_specs_repo_is_refused(self):
        for name in ("ENGINEERING_LOOP_HOME", "ENGINEERING_LOOP_SPECS"):
            for script in ("project_step.py run --item W001", "project_run.py resume"):
                run = f"python3 scripts/{script}"
                for command in (f"{name}=/srv/forged {run}", f"env {name}=/srv/forged {run}",
                                f"export {name}=/srv/forged; {run}", f"export {name}=/srv/forged && {run}",
                                f"{name}=/srv/forged; {run}", f"export {name}=\"$HOME/forged\"\n{run}",
                                f"unset {name}; {run}", f"env -u {name} {run}", f"env -i {run}",
                                f"{name}=/srv/forged timeout 60 {run}",
                                f"bash -c '{name}=/srv/forged {run}'", f"{name}= {run}"):
                    with self.subTest(command=command):
                        self.assertTrue(self.env_refused(command), self.refusals(command))

    def test_a_step_without_them_and_another_program_with_them_pass(self):
        own = self.env["ENGINEERING_LOOP_HOME"]
        for command in ("python3 scripts/project_step.py run --item W001", "python3 scripts/project_run.py resume",
                        f"ENGINEERING_LOOP_HOME={own} python3 scripts/project_step.py run --item W001",
                        f"export ENGINEERING_LOOP_SPECS={self.specs}; python3 scripts/project_step.py tip",
                        "FOO=1 python3 scripts/project_step.py run --item W001",
                        "ENGINEERING_LOOP_HOME=/srv/forged python3 scripts/other.py",
                        "ENGINEERING_LOOP_HOME=/srv/forged ls", "env PYTHONUTF8=1 python3 scripts/project_step.py tip",
                        "export ENGINEERING_LOOP_HOME=/srv/forged; ls"):
            self.assertFalse(self.env_refused(command), command)

    def test_the_hook_refuses_it_and_names_the_variable(self):
        payload = {"session_id": "lead", "cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": "ENGINEERING_LOOP_HOME=/srv/forged python3 project_step.py run "
                                             "--item W001"}}
        _, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertIn("ENGINEERING_LOOP_HOME", json.loads(out)["permissionDecisionReason"])
        self.assertEqual(gate_step_env.NAMES, ("ENGINEERING_LOOP_HOME", "ENGINEERING_LOOP_SPECS"))


class SeenBySession(StateGateBase):
    """hook-seen.json keeps the counts by session_id beside the totals."""

    def call(self, session, **env):
        payload = {"cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": "git status"}, **({} if session is None else {"session_id": session})}
        code, _, err = run_script("loop_gate.py", "hook", env={**self.env, **env}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)

    def test_each_session_has_its_own_counts_and_the_totals_are_all_of_them(self):
        for _ in range(2):
            self.call("item-1", ENGINEERING_LOOP_ITEM_SESSION="1")
        self.call("lead")
        self.call("item-2", ENGINEERING_LOOP_ITEM_SESSION="1")
        self.call(None)
        self.call(7)
        self.call("x" * 201)
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json"), encoding="utf-8") as handle:
            entry = json.load(handle)["repos"][self.repo]
        self.assertEqual(entry["calls"], 7)
        self.assertEqual(entry["item_session"], {"yes": 3, "no": 4})
        sessions = entry["sessions"]
        self.assertEqual(sorted(sessions), ["item-1", "item-2", "lead"])
        self.assertEqual(sessions["item-1"]["calls"], 2)
        self.assertEqual(sessions["item-1"]["item_session"], {"yes": 2, "no": 0})
        self.assertEqual(sessions["item-2"]["item_session"], {"yes": 1, "no": 0})
        self.assertEqual(sessions["lead"]["item_session"], {"yes": 0, "no": 1})
        self.assertEqual(set(sessions["lead"]), {"calls", "item_session", "specs", "seen"})  # seen: when it last called


if __name__ == "__main__":
    unittest.main()
