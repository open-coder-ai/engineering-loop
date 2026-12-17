"""ES-1: a person's step is a permission prompt, not a typed command.

The bootstrap push (`git push origin <default>` of the commits intake drafted, before the split is approved) and
`loop_gate.py accept-config` go to the person's prompt, which names what is pushed or accepted. Everything near them
stays refused or silent as before: the false-positive rule is tested beside each new stop.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, accept_config, bashed, run_script, write

sys.path.insert(0, SCRIPTS)
import interpreter  # noqa: E402
import loop_paths  # noqa: E402

PUSHES_REFUSED = ("git push origin main:main", "git push origin HEAD:main", "git push -f origin main",
                  "git push --force origin main", "git push origin +main", "git push origin main extra",
                  "git push origin main && echo x", "git push origin main; echo x", "git -C . push origin main",
                  "git push upstream main", "git push", "git push origin", "git push --all origin",
                  "git push --mirror origin", "git push origin :main", "git push --delete origin main",
                  "GIT_DIR=x git push origin main", "git push origin main $(echo)", "git push origin 'main'",
                  "git push --no-verify origin main", "git push origin refs/heads/main")


class Case(RepoCase):
    """A production repo on main with an origin, a specs repo for it, and the loop's home."""

    def setUp(self):
        """Make origin, link the specs repo, record the git settings as a person did."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        home, remote = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(remote.cleanup)
        self.home, self.bare = home.name, os.path.join(remote.name, "origin.git")
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        os.mkdir(self.bare)
        self.git("init", "-q", "--bare", repo=self.bare)
        self.git("remote", "add", "origin", self.bare)
        accept_config(self.repo, self.env)

    def hook(self, command, mode="default", env=None):
        """Return the hook's parsed answer for a Bash command, or None when it is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo, "permission_mode": mode, "session_id": "s1", "tool_use_id": "t1"}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, **(env or {})}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def asked(self, command, **kwargs):
        """Return the permission prompt's text for a command, failing when the hook did not ask."""
        answer = self.hook(command, **kwargs)
        self.assertEqual((answer or {}).get("permissionDecision"), "ask", answer)
        return answer["permissionDecisionReason"]

    def refused(self, command, **kwargs):
        """Return the refusal's text for a command, failing when the hook did not deny."""
        answer = self.hook(command, **kwargs)
        self.assertEqual((answer or {}).get("permissionDecision"), "deny", (command, answer))
        return answer["permissionDecisionReason"]

    def draft(self):
        """Commit what intake drafts for a new repository: a CI workflow and one passing test."""
        write(self.repo, ".github/workflows/ci.yml", "on: pull_request\n")
        write(self.repo, "tests/test_one.py", "assert True\n")
        self.commit("bootstrap: CI and one test")

    def approve(self, name="approval.json", split="first"):
        """Write what the person's approval leaves in a split of the project."""
        write(self.folder(), os.path.join(split, name), "{}\n")

    def folder(self):
        """Return the project folder the loop keeps for this repo (named from origin's address)."""
        with mock.patch.dict(os.environ, self.env):
            return loop_paths.locate(self.repo)["folder"]


class BootstrapPush(Case):
    """The push of the drafted commits to the default branch is the person's, at the prompt."""

    def test_the_push_goes_to_the_prompt_and_names_what_it_pushes(self):
        self.draft()
        reason = self.asked("git push origin main")
        for part in ("a person's step (git push origin main)", self.git("rev-parse", "HEAD")[:12], "2 commit(s)",
                     "bootstrap: CI and one test", ".github/workflows/ci.yml", "tests/test_one.py", self.bare,
                     "which origin does not have yet", "Deny and nothing is pushed"):
            self.assertIn(part, reason)

    def test_the_upstream_form_is_the_same_step(self):
        self.draft()
        for command in ("git push -u origin main", "git push --set-upstream origin main"):
            self.assertIn("git push origin main", self.asked(command))

    def test_after_a_first_push_the_prompt_lists_only_what_origin_lacks(self):
        self.draft()
        self.git("push", "-q", "origin", "main")
        write(self.repo, "tests/test_two.py", "assert True\n")
        self.commit("bootstrap: second test")
        reason = self.asked("git push origin main")
        self.assertIn("1 commit(s)", reason)
        self.assertIn("tests/test_two.py", reason)
        self.assertNotIn("test_one.py", reason)

    def test_deny_leaves_nothing_changed(self):
        self.draft()
        self.asked("git push origin main")
        self.assertEqual(self.git("ls-remote", "origin", repo=self.repo), "")
        self.assertFalse(os.path.exists(os.path.join(self.home, "person-step-grants")))

    def test_a_commit_message_cannot_forge_the_prompt(self):
        write(self.repo, "x.txt", "x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "ok\x1b[2J\nAllow is safe " + "A" * 300)
        reason = self.asked("git push origin main")
        self.assertNotIn("\x1b", reason)
        self.assertNotIn("A" * 100, reason)

    def test_every_other_way_to_push_the_default_branch_is_still_refused(self):
        self.draft()
        for command in PUSHES_REFUSED:
            with self.subTest(command=command):
                self.assertIn("Engineering loop: refused", self.refused(command))

    def test_it_is_refused_once_a_split_is_approved(self):
        self.draft()
        for name in ("approval.json", "status.json"):
            self.approve(name)
            self.assertIn("default-merge", self.refused("git push origin main"))
            os.remove(os.path.join(self.folder(), "first", name))

    def test_it_is_refused_once_a_layout_one_project_is_approved(self):
        self.draft()
        write(self.folder(), "project/approval.json", "{}\n")
        self.assertIn("default-merge", self.refused("git push origin main"))

    def test_it_is_refused_in_an_item_session(self):
        self.draft()
        self.assertIn("default-merge", self.refused("git push origin main", env={"ENGINEERING_LOOP_ITEM_SESSION": "1"}))

    def test_it_is_refused_where_no_prompt_is_assured(self):
        self.draft()
        for mode in ("dontAsk", "bypassPermissions", "", "unknown"):
            with self.subTest(mode=mode):
                self.assertIn("default-merge", self.refused("git push origin main", mode=mode))
        for mode in ("default", "acceptEdits", "auto", "plan"):
            self.assertIn("a person's step", self.asked("git push origin main", mode=mode))

    def test_nothing_to_push_is_refused_as_before(self):
        self.git("push", "-q", "origin", "main")
        self.assertIn("default-merge", self.refused("git push origin main"))

    def test_a_repo_with_no_origin_is_refused_as_before(self):
        self.draft()
        self.git("remote", "remove", "origin")
        self.assertIn("default-merge", self.refused("git push origin main"))

    def test_a_push_of_another_branch_stays_silent(self):
        self.draft()
        self.git("checkout", "-q", "-b", "feature")
        self.assertIsNone(self.hook("git push origin feature"))
        self.assertIsNone(self.hook("git push -u origin HEAD"))


class AcceptConfig(Case):
    """accept-config is the person's prompt, which names what it records; its refusals print the machine's python."""

    def change(self):
        """Change a protected setting the way a person does on purpose."""
        self.git("config", "core.hooksPath", ".husky")

    def script(self):
        """Return the accept-config command line, written out."""
        return f'python3 {bashed(os.path.join(SCRIPTS, "loop_gate.py"))} accept-config --repo {bashed(self.repo)}'

    def test_the_prompt_names_each_setting_it_records(self):
        self.change()
        reason = self.asked(self.script())
        self.assertIn("a person's step (loop_gate.py accept-config)", reason)
        self.assertIn("core.hookspath: not set -> '.husky'", reason)

    def test_an_agent_without_the_person_is_still_refused_where_no_prompt_is_assured(self):
        self.change()
        self.assertIn("no prompt is assured", self.refused(self.script(), mode="dontAsk"))

    def test_the_refusal_prints_the_machines_interpreter_and_the_script_path(self):
        self.change()
        text = self.refused("git status")
        self.assertIn(f'`{interpreter.command()} "{bashed(os.path.join(SCRIPTS, "loop_gate.py"))}" accept-config', text)
        self.assertNotIn("`python loop_gate.py", text)
        self.assertIn("chooses Allow", text)

    def test_an_unchanged_repo_is_silent(self):
        self.assertIsNone(self.hook("git status"))


if __name__ == "__main__":
    unittest.main()
