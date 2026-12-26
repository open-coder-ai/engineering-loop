"""`loop_gate.py git-hooks remove`: only the loop's own unchanged hooks go, an agent gets to it only through the
person's permission prompt, and a hook whose guard is gone refuses as before and says how to delete the loop's four."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, own_scripts, run_script
from test_project_unpark import AGENT

import sys
sys.path.insert(0, SCRIPTS)
import gate_hooks_remove  # noqa: E402
import loop_gate  # noqa: E402
import person_step  # noqa: E402

HOOKS = ("pre-commit", "commit-msg", "pre-push", "pre-merge-commit")
# the hook an earlier release (version 5) wrote, byte for byte but for the path
VERSION_5 = r"""#!/bin/sh
# engineering-loop git hook: written by loop_gate.py git-hooks install
# engineering-loop git hook version: 5
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR
GATE=/old/place/scripts/loop_gate.py
on_loop_branch() {
  case "$(git symbolic-ref --quiet HEAD 2>&1)" in refs/heads/loop/*) return 0;; esac
  return 1
}
on_project_branch() {
  case "$(git symbolic-ref --quiet HEAD 2>&1)" in refs/heads/project/*) return 0;; esac
  return 1
}
if [ ! -f "$GATE" ]; then
  echo "engineering-loop: $GATE is missing (the plugin moved or was updated)" >&2
  echo "engineering-loop: run loop_gate.py git-hooks install again from the plugin's current folder" >&2
  if on_loop_branch || on_project_branch; then exit 1; fi
  exit 0
fi
for PY in python3 python py; do
  ARG=
  [ "$PY" = py ] && ARG=-3
  if command -v "$PY" >/dev/null 2>&1 && "$PY" $ARG -c "" >/dev/null 2>&1; then
    OUT=$("$PY" $ARG "$GATE" check push --git-hook 2>&1)
    CODE=$?
    [ "$CODE" -eq 0 ] || printf '%s\n' "$OUT" >&2
    exit "$CODE"
  fi
done
echo "engineering-loop: no python on PATH; the loop's git hook did not run" >&2
if on_loop_branch || on_project_branch; then exit 1; fi
exit 0
"""


class Installed(unittest.TestCase):
    """A repository with the loop's four git hooks installed."""

    def setUp(self):
        self.project = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(helpers.rmtree, self.project)
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.env = {"ENGINEERING_LOOP_HOME": home, "ENGINEERING_LOOP_SPECS": ""}
        subprocess.run(["git", "init", "-q", self.project], check=True)
        code, out, err = run_script("loop_gate.py", "git-hooks", "install", "--repo", self.project, env=self.env)
        self.assertEqual(code, 0, out + err)

    def write(self, path, text):
        """Write a file."""
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def text(self, path):
        """Return a file's text."""
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def hook(self, name):
        """Return one hook's path."""
        return os.path.join(self.project, ".git", "hooks", name)

    def hooks_there(self):
        """Return the names of the four hooks that are there."""
        return [name for name in HOOKS if os.path.exists(self.hook(name))]

    def allowed(self, *args):
        """Send an agent's command to the hook and, once it asked the person, run it with the grant (the Allow)."""
        command = own_scripts(" ".join(["python3", "loop_gate.py", *args]))
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.project, "session_id": "s-1",
                   "permission_mode": "default", "tool_use_id": "t", "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        said = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(said["permissionDecision"], "ask", said)
        env = {**self.env, **AGENT, person_step.SESSION_ENV: "s-1"}
        return said["permissionDecisionReason"], run_script("loop_gate.py", *args, cwd=self.project, env=env)


class GitHooksRemove(Installed):
    """loop_gate.py git-hooks remove."""

    def test_the_persons_allow_removes_the_loops_hooks_and_the_prompt_lists_them(self):
        reason, (code, out, err) = self.allowed("git-hooks", "remove")
        self.assertEqual(code, 0, out + err)
        for name in HOOKS:
            self.assertIn(self.hook(name), reason)
        self.assertEqual(self.hooks_there(), [])

    def test_only_the_loops_own_unchanged_hooks_go_and_the_rest_are_named(self):
        with open(self.hook("pre-commit"), "a", encoding="utf-8") as handle:
            handle.write("echo mine\n")
        self.write(self.hook("commit-msg"), "#!/bin/sh\nexit 0\n")
        self.write(self.hook("pre-push"), VERSION_5)
        reason, (code, out, err) = self.allowed("git-hooks", "remove")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pre-merge-commit", reason)
        self.assertEqual(self.hooks_there(), ["pre-commit", "commit-msg"])
        self.assertRegex(out, r"left .*pre-commit.*changed")
        self.assertRegex(out, r"left .*commit-msg.*not the loop's")

    def test_an_agent_alone_is_refused_and_nothing_goes(self):
        code, out, err = run_script("loop_gate.py", "git-hooks", "remove", cwd=self.project,
                                    env={**self.env, **AGENT})
        self.assertEqual(code, 1, out + err)
        self.assertIn("person's own terminal", out)
        self.assertEqual(self.hooks_there(), list(HOOKS))

    def test_a_hook_that_cannot_be_removed_leaves_all_of_them(self):
        before = [self.text(self.hook(name)) for name in HOOKS]
        real = os.remove

        def refuse(path):
            if path == self.hook("pre-push"):
                raise OSError("held")
            real(path)

        with mock.patch("os.remove", refuse), self.assertRaises(OSError):
            gate_hooks_remove.remove(gate_hooks_remove.found(self.project)[0])
        self.assertEqual([self.text(self.hook(name)) for name in HOOKS], before)

    def test_a_line_added_to_the_gate_line_counts_as_a_change(self):
        text = self.text(self.hook("pre-commit"))
        start = text.index("\nGATE=") + 1
        end = text.index("\n", start)
        self.write(self.hook("pre-commit"), text[:end] + "; exit 0" + text[end:])
        self.assertNotIn(self.hook("pre-commit"), gate_hooks_remove.found(self.project)[0])

    def test_no_repository_has_no_hooks(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(gate_hooks_remove.found(folder), ([], []))


@unittest.skipIf(os.name == "nt", "the git hook is a POSIX shell script")
class GuardMissing(Installed):
    """A hook whose guard is not at its path: it refuses as before, and says how to delete the loop's hooks."""

    def run_hook(self, branch):
        """Run the installed pre-commit, its guard's path changed to a missing one, on a branch."""
        subprocess.run(["git", "-C", self.project, "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
        text = loop_gate.hook_text("pre-commit")
        self.write(self.hook("pre-commit"), text.replace("loop_gate.py", "gone_gate.py"))
        return subprocess.run([helpers.SH, ".git/hooks/pre-commit"], cwd=self.project, capture_output=True, text=True,
                              check=False)

    def test_it_refuses_as_before_and_says_how_to_delete_the_four_hooks(self):
        for branch, code in (("loop/001-x", 1), ("project/big", 1), ("main", 0)):
            with self.subTest(branch=branch):
                done = self.run_hook(branch)
                self.assertEqual(done.returncode, code, done.stderr)
                self.assertIn("git-hooks install", done.stderr)
                self.assertIn("delete pre-commit, commit-msg, pre-merge-commit and pre-push in .git/hooks",
                              done.stderr)


if __name__ == "__main__":
    unittest.main()
