"""Tests for G3 part 1: a spec folder's tests-lock.json is guarded from agent writes the way the project's is."""
import json
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_state_integrity import MARKER, StateGateBase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

LOCK_SCRIPT = os.path.join(SCRIPTS, "check_tests_locked.py")


class SpecLockGate(StateGateBase):
    """A hand edit of a spec folder's tests lock is refused; the lock script and the other spec files stay silent."""

    def setUp(self):
        """Give the spec folder of item 001, and a second spec folder, a committed tests lock."""
        super().setUp()
        self.other = os.path.join(self.folder, "002-import")
        self.locks = [os.path.join(self.spec, "tests-lock.json"), os.path.join(self.other, "tests-lock.json")]
        for lock in self.locks:
            write(os.path.dirname(lock), "tests-lock.json", '{"tasks": {}}\n')
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "locks", repo=self.specs)

    def test_G3_a_shell_write_to_a_spec_folders_tests_lock_is_refused(self):
        for lock in self.locks:
            for command in (f"echo '{{}}' > {lock}", f"printf x >> {lock}", f"sed -i s/a/b/ {lock}",
                            f"cp other.json {lock}", f"mv {lock} old.json", f"rm -f {lock}", f"truncate -s 0 {lock}",
                            f"python3 -c \"open('{lock}', 'w').write('x')\"",
                            f"cd {os.path.dirname(lock)} && echo x > tests-lock.json",
                            f"rm -rf {os.path.dirname(lock)}", f"rm {os.path.dirname(lock)}/*.json"):
                with self.subTest(command=command):
                    self.assertTrue(self.state_refused(command), self.refusals(command))

    def test_G3_write_and_edit_of_a_spec_folders_tests_lock_are_refused(self):
        for lock in self.locks:
            for tool in ("Write", "Edit", "MultiEdit"):
                answer = self.file_tool(tool, lock)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, lock))
                self.assertIn(MARKER, answer["permissionDecisionReason"], (tool, lock))
                self.assertIn("tests-lock.json", answer["permissionDecisionReason"])
            answer = self.file_tool("Write", lock.replace("tests-lock.json", "TESTS-LOCK.JSON."))
            self.assertIn(MARKER, (answer or {}).get("permissionDecisionReason", ""), lock)

    def test_G3_a_hard_link_to_a_spec_folders_tests_lock_is_refused(self):
        link = os.path.join(self.repo, "lock-link.json")
        try:
            os.link(self.locks[0], link)
        except (OSError, NotImplementedError, AttributeError) as error:
            self.skipTest(f"no hard links on this filesystem: {error}")
        self.assertIn(MARKER, self.file_tool("Write", link)["permissionDecisionReason"])

    def test_G3_the_lock_script_reading_and_the_other_spec_files_stay_silent(self):
        lock = self.locks[0]
        for command in (f"python \"{LOCK_SCRIPT}\" lock {self.spec} --task T01 --commit HEAD",
                        f"python \"{LOCK_SCRIPT}\" verify-lock {self.spec}", f"cat {lock}", f"cp {lock} copy.json",
                        f"git -C {self.specs} add -- {lock}", f"python3 -c \"print(open('{lock}').read())\"",
                        f"echo x > {os.path.join(self.spec, 'plan.md')}",
                        f"echo x > {os.path.join(self.spec, 'tests-lock.json.bak')}"):
            with self.subTest(command=command):
                self.assertFalse(self.state_refused(command), self.refusals(command))
        for path in (os.path.join(self.spec, "plan.md"), os.path.join(self.repo, "tests-lock.json"),
                     os.path.join(self.specs, "other", "tests-lock.json")):
            self.assertIsNone(self.file_tool("Write", path), path)

    def test_G3_the_build_stages_lock_step_stays_silent_in_an_item_session_and_writes_the_lock(self):
        """Lock a tests commit and stage the lock in the specs repo, each command as the skills spell it, judged by
        the hook with the driver's mark and then run; then commit it."""
        env = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}
        self.git("rm", "-q", "--", os.path.join(self.spec, "item.json"), repo=self.specs)  # one item, no project run
        self.git("commit", "-q", "-m", "one item", repo=self.specs)
        write(self.repo, "tests/test_export.py", "import unittest\n")
        self.commit("[001] T01 tests: export")
        tests = self.git("rev-parse", "HEAD").strip()
        os.remove(os.path.join(self.spec, ".run", "run-log.jsonl"))  # the fixture's placeholder is not a run log
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                                    "--test", "tests/test_export.py::test_export", "--output", "FAIL test_export")
        self.assertEqual(code, 0, out + err)
        lock = os.path.join(self.spec, "tests-lock.json")
        steps = [f'python "{LOCK_SCRIPT}" lock {self.spec} --task T01 --commit {tests}',
                 f"git -C {self.specs} add -- {os.path.join(self.spec, 'spec.md')} {lock}"]
        for command in steps:
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                       "tool_input": {"command": command}}
            code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
            self.assertEqual((code, out.strip()), (0, ""), (command, out, err))
            done = subprocess.run(command.replace("python ", f"{sys.executable} ", 1), shell=True, cwd=self.repo,
                                  env={**os.environ, **env}, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, (command, done.stdout, done.stderr))
        with open(lock, encoding="utf-8") as handle:
            self.assertIn("tests/test_export.py", json.dumps(json.load(handle)))
        self.git("commit", "-q", "-m", "export 001: build T01 tests lock", repo=self.specs)
        shown = self.git("show", "--name-only", "--format=%s", "HEAD", repo=self.specs)
        self.assertIn("001-export/tests-lock.json", shown)

    def test_G3_state_file_names_a_spec_folders_tests_lock_only(self):
        project = self.folder
        self.assertTrue(loop_gate.state_file(os.path.join(project, "001-export", "tests-lock.json"), project))
        self.assertTrue(loop_gate.state_file(os.path.join(project, "project", "tests-lock.json"), project))
        self.assertFalse(loop_gate.state_file(os.path.join(project, "tests-lock.json"), project))
        self.assertFalse(loop_gate.state_file(os.path.join(project, "001-export", "x", "tests-lock.json"), project))


if __name__ == "__main__":
    unittest.main()
