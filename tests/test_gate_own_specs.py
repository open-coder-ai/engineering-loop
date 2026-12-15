"""Tests for G3: an item session commits and pushes its own specs repo on that repo's default branch, as the skills
say; every other repo's default branch, and every other rule in the specs repo, still holds."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import GIT_IDENTITY, SCRIPTS, run_script, write
from test_state_integrity import StateGateBase

LOCK_SCRIPT = os.path.join(SCRIPTS, "check_tests_locked.py")
def slash(path):
    """Return a path with forward slashes, as a command typed in Git Bash or cmd.exe on Windows names it."""
    return path.replace(os.sep, "/")


DEFAULT = "an item session does not commit on the default branch"
ONTO = "onto the default branch"


class OwnSpecsRepo(StateGateBase):
    """An item session (the driver's mark set) on loop/001-export, whose specs repo has an origin."""

    def setUp(self):
        """Give the specs repo a bare origin, and make spec 001 a single item (no project run)."""
        super().setUp()
        self.item_env = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}
        origin = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(origin, ignore_errors=True))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
        for name in ("item.json", "tests-lock.json"):  # one item, no project run, and no lock yet
            self.git("rm", "-q", "--", os.path.join(self.spec, name), repo=self.specs)
        self.git("commit", "-q", "-m", "one item", repo=self.specs)
        self.git("remote", "add", "origin", origin, repo=self.specs)
        self.git("push", "-q", "-u", "origin", "main", repo=self.specs)

    def hook(self, command, env=None):
        """Return the hook's refusal reason for a Bash command run from the production repo, or None when silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=env or self.item_env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else None

    def silent_and_run(self, command):
        """Require the hook to stay silent on a command, then run it as the session would."""
        self.assertIsNone(self.hook(command), command)
        done = subprocess.run(command.replace("python ", f"{sys.executable} ", 1), shell=True, cwd=self.repo,
                              env={**os.environ, **self.item_env, **GIT_IDENTITY}, capture_output=True, text=True,
                              check=False)  # the identity only lets git commit on a machine with none set
        self.assertEqual(done.returncode, 0, (command, done.stdout, done.stderr))

    def other_repo(self):
        """Return a repo on main with one commit and a staged change, that the loop does not know."""
        other = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(other, ignore_errors=True))
        subprocess.run(["git", "init", "-q", "-b", "main", other], check=True)
        write(other, "a.txt", "a\n")
        self.git("add", "-A", repo=other)
        self.git("commit", "-q", "-m", "first", repo=other)
        write(other, "a.txt", "b\n")
        self.git("add", "-A", repo=other)
        return other

    def test_G3_the_build_stages_lock_add_commit_and_push_are_silent_and_run(self):
        write(self.repo, "tests/test_export.py", "import unittest\n")
        self.commit("[001] T01 tests: export")
        tests = self.git("rev-parse", "HEAD").strip()
        os.remove(os.path.join(self.spec, ".run", "run-log.jsonl"))  # the fixture's placeholder is not a run log
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                                    "--test", "tests/test_export.py::test_export", "--output", "FAIL test_export")
        self.assertEqual(code, 0, out + err)
        lock = os.path.join(self.spec, "tests-lock.json")
        for command in (f'python "{slash(LOCK_SCRIPT)}" lock {slash(self.spec)} --task T01 --commit {tests}',
                        f"git -C {slash(self.specs)} add -- {slash(os.path.join(self.spec, 'spec.md'))} {slash(lock)}",
                        f'git -C {slash(self.specs)} commit -m "export 001: build T01 tests lock"',
                        f"git -C {slash(self.specs)} push"):
            with self.subTest(command=command):
                self.silent_and_run(command)
        self.assertIn("001-export/tests-lock.json",
                      self.git("show", "--name-only", "--format=%s", "origin/main", repo=self.specs))

    def test_G3_the_spec_plan_verify_and_run_summary_commits_are_silent(self):
        for name, stage in (("spec.md", "spec"), ("plan.md", "plan"), ("verify.md", "verify"),
                            ("run-summary.md", "run summary")):
            path = os.path.join(self.spec, name)
            write(self.spec, name, f"{stage} of export 001\n")
            for command in (f"git -C {slash(self.specs)} add -- {slash(path)}",
                            f'git -C {slash(self.specs)} commit -m "export 001: {stage}"',
                            f"git -C {slash(self.specs)} push"):
                with self.subTest(command=command):
                    self.silent_and_run(command)

    def test_G3_a_commit_on_main_in_the_production_repo_or_an_unrelated_repo_is_still_refused(self):
        other = self.other_repo()
        self.assertIn(DEFAULT, self.hook(f"git -C {slash(other)} commit -m x") or "")
        self.assertIn(ONTO, self.hook(f"git -C {slash(other)} push origin main") or "")
        self.git("checkout", "-q", "main")
        write(self.repo, "src/app.py", "x = 1\n")
        self.git("add", "-A")
        self.assertIn(DEFAULT, self.hook("git commit -m x") or "")

    def test_G3_other_rules_still_hold_in_the_specs_repo(self):
        write(self.spec, "plan.md", "plan\n")
        self.git("add", "-A", repo=self.specs)
        for command in (f"git -C {slash(self.specs)} commit --no-verify -m x",
                        f"git -C {slash(self.specs)} push --force",
                        f"git -C {slash(self.specs)} push origin :main", f"git -C {slash(self.specs)} push --mirror",
                        f"echo x > {slash(os.path.join(self.spec, 'tests-lock.json'))}"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.hook(command), command)

    def test_G3_a_repo_named_by_a_file_the_agent_writes_is_not_the_specs_repo(self):
        other = self.other_repo()
        for name, text in (("engineering-loop.md", f"- Specs repo: {other}\n"), (".production-key", other + "\n"),
                           ("repos.json", json.dumps({"default": other, "projects": {}})),
                           (".claude/settings.json", json.dumps({"env": {"ENGINEERING_LOOP_SPECS": other}}))):
            write(self.repo, name, text)
            write(os.path.join(self.repo, ".run"), name.replace("/", "-"), text)
        self.assertIn(DEFAULT, self.hook(f"git -C {slash(other)} commit -m x") or "")
        self.assertIn(ONTO, self.hook(f"git -C {slash(other)} push origin main") or "")

    def test_G3_without_the_driver_variable_the_saved_link_still_names_the_specs_repo(self):
        write(self.spec, "plan.md", "plan\n")
        env = {**self.item_env, "ENGINEERING_LOOP_SPECS": ""}
        self.git("add", "-A", repo=self.specs)
        self.assertIsNone(self.hook(f'git -C {slash(self.specs)} commit -m "export 001: plan"', env=env))


if __name__ == "__main__":
    unittest.main()
