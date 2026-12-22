"""Tests for a dry run driven by hand: its session has no ENGINEERING_LOOP_HOME, so the gate reads the person's loop
home, and must still find the sandbox's specs repo there. No agent runs: the gate's hook is given the calls."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import interpreter  # noqa: E402

NO_SPECS = "no specs repo is set for "
ASK = "stop and ask the person to run this in their own terminal (not the agent): python3 "


class Standalone(unittest.TestCase):
    """A sandbox started as a hand-driven session starts it, with the person's HOME in a temp folder."""

    def setUp(self):
        root = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        home, temp = os.path.join(root, "home"), os.path.join(root, "tmp")
        os.makedirs(home)
        os.makedirs(temp)
        self.env = {"HOME": home, "USERPROFILE": home, "TMPDIR": temp, "TMP": temp, "TEMP": temp,
                    "ENGINEERING_LOOP_HOME": "", "ENGINEERING_LOOP_SPECS": ""}
        self.person = os.path.join(home, ".engineering-loop")
        self.sandbox = os.path.join(root, "sandbox")
        code, out, err = run_script("dry_run.py", "start", "--dir", self.sandbox, "--case", "word-count",
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.production = os.path.join(self.sandbox, "production")
        self.specs = os.path.join(self.sandbox, "specs")

    def git(self, *args):
        """Run git in the sandbox's production repo."""
        subprocess.run(["git", "-C", self.production, *args], capture_output=True, check=True)

    def build(self):
        """Stage a build change on the loop branch, as the build stage does before its first commit."""
        self.git("checkout", "-q", "-b", "loop/top-words")
        write(self.production, "wordcount/top.py", "TOP = 1\n")
        self.git("add", "-A")

    def hook(self, command, env=None):
        """Return the gate's reason for refusing a command in the production repo, "" when it says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.production,
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=env or self.env, cwd=self.production,
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def test_the_build_commit_is_judged_with_the_sandboxs_specs_repo(self):
        self.build()
        reason = self.hook('git commit -s -m "feat: top"')
        self.assertNotIn(NO_SPECS, reason)
        lead = {**self.env, "ENGINEERING_LOOP_HOME": os.path.join(self.sandbox, "loop-home")}
        self.assertEqual(reason, self.hook('git commit -s -m "feat: top"', lead))
        self.assertIn("spec first", reason)  # the gate's ordinary rule still applies

    def test_a_run_started_on_the_quick_path_is_held_to_it_by_the_hand_driven_gate(self):
        for words in (("split", "add", "--name", "single"), ("add", "--name", "top-words", "--split", "single")):
            code, out, err = run_script("dry_run.py", "exec", "loop_features.py", *words, env=self.env,
                                        cwd=self.production)
            self.assertEqual(code, 0, out + err)
        folder = os.path.join(self.specs, "word-count", "single", "top-words")
        self.git("checkout", "-q", "-B", "loop/top-words")
        code, out, err = run_script("dry_run.py", "exec", "quick_record.py", "start", folder, "--repo", ".",
                                    "--base", "main", env=self.env, cwd=self.production)
        self.assertEqual(code, 0, out + err)
        write(folder, "spec.md", "# Spec\n")
        write(folder, "plan.md", "# Plan\n")
        write(self.production, "wordcount/top.py", "TOP = 1\n")
        self.git("add", "-A")
        reason = self.hook('git commit -s -m "feat: top"')
        self.assertNotIn(NO_SPECS, reason)
        self.assertIn("quick path: the person has not approved this brief", reason)

    def test_the_persons_specs_variable_does_not_replace_the_sandboxs_specs_repo(self):
        self.build()
        other = os.path.join(os.path.dirname(self.sandbox), "other-specs")
        reason = self.hook('git commit -s -m "feat: top"', {**self.env, "ENGINEERING_LOOP_SPECS": other})
        self.assertIn("spec first", reason)
        self.assertNotIn(other, reason)

    def test_start_still_saves_no_link_in_the_persons_home(self):
        self.assertFalse(os.path.exists(os.path.join(self.person, "repos.json")))

    def test_with_nothing_recorded_the_gate_still_refuses_and_tells_the_person_what_to_run(self):
        self.build()
        os.remove(os.path.join(self.person, "dry-run-sandboxes.json"))
        os.remove(os.path.join(self.sandbox, "loop-home", "dry-run-sandboxes.json"))
        write(self.person, "dry-run-sandboxes.json",
              json.dumps({self.sandbox: {"token": "t", "parent": os.path.dirname(self.sandbox)}}))
        reason = self.hook('git commit -s -m "feat: top"')
        self.assertIn(NO_SPECS, reason)
        self.assertIn(ASK, reason)
        self.assertIn(f"set --repo {interpreter.path_word(self.production)} --specs <folder of their specs repo>", reason)


class RealRepo(unittest.TestCase):
    """A real user's repo after first-run setup: the link setup saves is the one the hook reads."""

    def test_after_first_run_setup_the_build_commit_finds_the_specs_repo(self):
        root = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        home, repo = os.path.join(root, "home"), os.path.join(root, "app")
        os.makedirs(home)
        os.makedirs(repo)
        env = {"HOME": home, "USERPROFILE": home, "ENGINEERING_LOOP_HOME": "", "ENGINEERING_LOOP_SPECS": "",
               "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "T",
               "GIT_COMMITTER_EMAIL": "t@example.invalid"}

        def git(*args):
            subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True, env={**os.environ, **env})

        git("init", "-q", "-b", "main")
        write(repo, "app.py", "A = 1\n")
        git("add", "-A")
        git("commit", "-q", "-m", "start")
        code, out, err = run_script("onboard.py", "run", "--first-run", "--model-explore", "haiku",
                                    "--model-write", "sonnet", "--model-review", "opus", "--model-lead", "opus",
                                    env=env, cwd=repo)
        self.assertEqual(code, 0, out + err)
        git("checkout", "-q", "-b", "loop/top-words")
        write(repo, "app.py", "A = 2\n")
        git("add", "-A")
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": repo,
                   "tool_input": {"command": 'git commit -s -m "feat: two"'}}
        code, out, err = run_script("loop_gate.py", "hook", env=env, cwd=repo, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        self.assertNotIn(NO_SPECS, out)
        self.assertIn("spec first", out)


if __name__ == "__main__":
    unittest.main()
