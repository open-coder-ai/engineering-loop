"""`loop_gate.py git-hooks remove` and `onboard.py remove`: what they take away and what they leave, the one question,
all or nothing, and that an agent gets to them only through the person's permission prompt."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, file_url, own_scripts, run_script
from test_project_unpark import AGENT

import sys
sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import gate_hooks_remove  # noqa: E402
import onboard  # noqa: E402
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


class SetUp(unittest.TestCase):
    """A project set up as a small run does it: notes inside, the git hooks, the exclude line, the saved link."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(helpers.rmtree, self.top)
        os.mkdir(os.path.join(self.top, "home"))
        config = self.write(os.path.join(self.top, "home", ".gitconfig"),
                            "[user]\n\tname = Test Person\n\temail = person@example.com\n")
        self.loop_home = os.path.join(self.top, "loop-home")
        self.env = {"ENGINEERING_LOOP_HOME": self.loop_home, "GIT_CONFIG_GLOBAL": config,
                    "HOME": os.path.join(self.top, "home"), "USERPROFILE": os.path.join(self.top, "home"),
                    "ENGINEERING_LOOP_SPECS": "",
                    "ENGINEERING_LOOP_MARKETPLACE_URL": file_url(os.path.join(SCRIPTS, "..", ".claude-plugin",
                                                                              "plugin.json"))}
        helpers.fake_gh(self, self.env)
        self.project = os.path.join(self.top, "proj")
        os.mkdir(self.project)
        code, out, err = run_script("onboard.py", "run", "--repo", self.project, "--git-init", "--git-hooks", "yes",
                                    "--short", "--test-command", "true", "--no-models",
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.notes = os.path.join(self.project, ".engineering-loop")
        self.exclude = os.path.join(self.project, ".git", "info", "exclude")

    def write(self, path, text):
        """Write a file and return its path."""
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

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

    def links(self):
        """Return the saved links."""
        return json.loads(self.text(os.path.join(self.loop_home, "repos.json")))["projects"]

    def person(self, *argv, answer="y"):
        """Run onboard.py in this process as a person's terminal does, answering the question; return (code, output,
        the questions asked)."""
        asked = []

        def reply(question=""):
            asked.append(question)
            return answer

        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(check_backlog, "agent_signal", lambda: None), \
                mock.patch("builtins.input", reply), contextlib.redirect_stdout(out):
            code = onboard.main(list(argv))
        return code, out.getvalue(), asked

    def allowed(self, script, *args):
        """Send an agent's command to the hook and, once it asked the person, run it with the grant (the Allow)."""
        command = own_scripts(" ".join(["python3", script, *args]))
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.project, "session_id": "s-1",
                   "permission_mode": "default", "tool_use_id": "t", "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        said = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(said["permissionDecision"], "ask", said)
        env = {**self.env, **AGENT, person_step.SESSION_ENV: "s-1"}
        return said["permissionDecisionReason"], run_script(script, *args, cwd=self.project, env=env)


class OnboardRemove(SetUp):
    """onboard.py remove."""

    def test_it_says_what_goes_and_what_stays_asks_once_and_then_the_loop_is_not_set_up(self):
        code, out, asked = self.person("remove", "--repo", self.project)
        self.assertEqual((code, len(asked)), (0, 1), out)
        takes, leaves = out.split("leaves:", 1)
        for said in ("pre-commit", "pre-merge-commit", "repos.json"):
            self.assertIn(said, takes)
        self.assertNotIn("/.engineering-loop/", takes)
        self.assertIn(self.notes, leaves)
        self.assertIn(f"the line /.engineering-loop/ in {self.exclude}", leaves)
        self.assertEqual(self.hooks_there(), [])
        self.assertIn("/.engineering-loop/", self.text(self.exclude))
        subprocess.run(["git", "-C", self.project, "add", "."], check=True, env={**os.environ, **self.env})
        staged = subprocess.run(["git", "-C", self.project, "diff", "--cached", "--name-only"], capture_output=True,
                                text=True, check=True, env={**os.environ, **self.env}).stdout
        self.assertNotIn(".engineering-loop", staged)
        self.assertEqual(self.links(), {})
        self.assertTrue(os.path.isdir(self.notes))
        code, out, _ = run_script("onboard.py", "status", "--repo", self.project, env=self.env)
        self.assertEqual(code, 1, out)
        self.assertIn("setup needed", out)

    def test_the_notes_go_only_when_the_person_says_so_and_the_projects_own_things_stay(self):
        mine = self.write(os.path.join(self.project, "a.py"), "x = 1\n")
        for args in (("add", "a.py"), ("commit", "-q", "-m", "mine", "--no-verify"), ("branch", "loop/mine")):
            subprocess.run(["git", "-C", self.project, *args], check=True, env={**os.environ, **self.env})
        code, out, _ = self.person("remove", "--repo", self.project, "--notes")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.notes))
        self.assertIn(f"the line /.engineering-loop/ in {self.exclude}", out.split("leaves:", 1)[0])
        self.assertNotIn(".engineering-loop", self.text(self.exclude))
        self.assertEqual(self.text(mine), "x = 1\n")
        log = subprocess.run(["git", "-C", self.project, "log", "--all", "--format=%s"], capture_output=True,
                             text=True, check=True, env={**os.environ, **self.env}).stdout
        self.assertIn("mine", log)
        self.assertIn("loop/mine", subprocess.run(["git", "-C", self.project, "branch"], capture_output=True,
                                                  text=True, check=True).stdout)

    def test_no_as_the_answer_removes_nothing(self):
        before = self.text(self.exclude), self.links()
        for answer in ("", "n", "no"):
            code, out, asked = self.person("remove", "--repo", self.project, "--notes", answer=answer)
            self.assertEqual((code, len(asked)), (1, 1), out)
            self.assertIn("nothing was removed", out)
        self.assertEqual((self.text(self.exclude), self.links()), before)
        self.assertEqual(self.hooks_there(), list(HOOKS))
        self.assertTrue(os.path.isdir(self.notes))

    def test_a_step_that_fails_puts_everything_back(self):
        before = self.text(self.exclude), self.links(), self.text(self.hook("pre-commit"))
        mode = os.stat(self.hook("pre-commit")).st_mode
        real = os.rename

        def rename(source, target):
            if source == self.notes:
                raise OSError("held")
            real(source, target)

        with mock.patch("os.rename", rename):
            code, out, _ = self.person("remove", "--repo", self.project, "--notes")
        self.assertEqual(code, 1, out)
        self.assertEqual((self.text(self.exclude), self.links(), self.text(self.hook("pre-commit"))), before)
        self.assertEqual(os.stat(self.hook("pre-commit")).st_mode, mode)
        self.assertEqual(self.hooks_there(), list(HOOKS))

    def test_a_changed_hook_and_the_persons_own_hook_are_left_and_named(self):
        with open(self.hook("pre-commit"), "a", encoding="utf-8") as handle:
            handle.write("echo mine\n")
        self.write(self.hook("pre-push"), "#!/bin/sh\nexit 0\n")
        code, out, _ = self.person("remove", "--repo", self.project)
        self.assertEqual(code, 0, out)
        leaves = out.split("leaves:", 1)[1]
        self.assertIn(self.hook("pre-commit"), leaves)
        self.assertIn(self.hook("pre-push"), leaves)
        self.assertEqual(self.hooks_there(), ["pre-commit", "pre-push"])

    def test_an_agent_alone_is_refused_and_nothing_goes(self):
        for script, args in (("onboard.py", ("remove",)), ("loop_gate.py", ("git-hooks", "remove"))):
            with self.subTest(script=script):
                code, out, err = run_script(script, *args, cwd=self.project, env={**self.env, **AGENT})
                self.assertEqual(code, 1, out + err)
                self.assertIn("person's own terminal", out)
        self.assertEqual(self.hooks_there(), list(HOOKS))
        self.assertEqual(len(self.links()), 1)

    def test_the_persons_allow_is_the_one_question_and_the_prompt_lists_what_goes(self):
        reason, (code, out, err) = self.allowed("onboard.py", "remove")
        self.assertEqual(code, 0, out + err)
        for said in ("It takes away", "pre-commit", "/.engineering-loop/", "It leaves", self.notes):
            self.assertIn(said, reason)
        self.assertEqual((self.hooks_there(), self.links()), ([], {}))

    def test_a_folder_that_is_not_set_up_says_so_and_asks_nothing(self):
        other = os.path.join(self.top, "other")
        subprocess.run(["git", "init", "-q", other], check=True)
        code, out, asked = self.person("remove", "--repo", other)
        self.assertEqual((code, asked), (0, []), out)
        self.assertIn("nothing to remove", out)


class GitHooksRemove(SetUp):
    """loop_gate.py git-hooks remove."""

    def test_only_the_loops_own_unchanged_hooks_go_and_the_rest_are_named(self):
        with open(self.hook("pre-commit"), "a", encoding="utf-8") as handle:
            handle.write("echo mine\n")
        self.write(self.hook("commit-msg"), "#!/bin/sh\nexit 0\n")
        self.write(self.hook("pre-push"), VERSION_5)
        reason, (code, out, err) = self.allowed("loop_gate.py", "git-hooks", "remove")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pre-merge-commit", reason)
        self.assertEqual(self.hooks_there(), ["pre-commit", "commit-msg"])
        self.assertRegex(out, r"left .*pre-commit.*changed")
        self.assertRegex(out, r"left .*commit-msg.*not the loop's")
        self.assertEqual(len(self.links()), 1)

    def test_a_line_added_to_the_gate_line_counts_as_a_change(self):
        text = self.text(self.hook("pre-commit"))
        start = text.index("\nGATE=") + 1
        end = text.index("\n", start)
        self.write(self.hook("pre-commit"), text[:end] + "; exit 0" + text[end:])
        self.assertNotIn(self.hook("pre-commit"), gate_hooks_remove.found(self.project)[0])


class HooksFolder(unittest.TestCase):
    """What gate_hooks_remove finds where there is nothing."""

    def test_no_repository_has_no_hooks(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(gate_hooks_remove.found(folder), ([], []))


if __name__ == "__main__":
    unittest.main()
