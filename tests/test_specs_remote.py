"""SPECS-REMOTE-STEP: `specs_remote.py add` is a person's step that gives the specs repo its remote, and the gate still
refuses `git remote add` there (INTAKE-FIX S-I3)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, own_scripts, run_script
from test_check_backlog import PERSON

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import specs_remote  # noqa: E402
from helpers import person_only  # noqa: E402

URL = "https://github.com/acme/demo-specs.git"
SESSION = "s-remote"
SCRIPT = os.path.join(SCRIPTS, "specs_remote.py")


class Base(unittest.TestCase):
    """A specs repo with a commit and no remote, a loop folder of its own, and a way to ask the hook and run the step."""

    def setUp(self):
        """Make the specs repo and the loop folder."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)
        self.specs, self.home = os.path.join(self.root, "specs"), os.path.join(self.root, "home")
        subprocess.run(["git", "init", "-q", self.specs], check=True)
        subprocess.run(["git", "-C", self.specs, "-c", "user.name=a", "-c", "user.email=a@b.c", "commit", "-q",
                        "--allow-empty", "-m", "x"], check=True)
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": self.specs}

    def remotes(self):
        """Return the specs repo's remotes as `name url` lines."""
        out = subprocess.run(["git", "-C", self.specs, "remote", "-v"], capture_output=True, text=True, check=True)
        return sorted({line.rsplit(" ", 1)[0] for line in out.stdout.splitlines()})

    def hook(self, command, mode="auto", session=SESSION):
        """Send a pre-tool event for a Bash command run in the specs repo; return the hook's decision and its reason."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.specs, "session_id": session,
                   "tool_use_id": "toolu_1", "permission_mode": mode, "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        said = json.loads(out)["hookSpecificOutput"] if out.strip() else {}
        return said.get("permissionDecision"), said.get("permissionDecisionReason", "")

    def step(self, *words, env=None, cwd=None):
        """Run the step as a child process; return (exit code, output). `env` is the child's environment only."""
        done = subprocess.run([sys.executable, SCRIPT, *words], capture_output=True, text=True, cwd=cwd or self.root,
                              env={**os.environ, **self.env, **(env or {})}, check=False)
        return done.returncode, done.stdout + done.stderr


class InAnAgentsShell(Base):
    """The step runs in an agent's shell only on the person's grant, and the grant serves once."""

    def agent(self):
        """Return the environment of an agent's shell that names its own session."""
        return {**PERSON, "CLAUDECODE": "1", person_step.SESSION_ENV: SESSION}

    def test_the_step_is_refused_without_a_grant_and_adds_no_remote(self):
        code, out = self.step("add", self.specs, URL, env=self.agent())
        self.assertEqual(code, 1, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)
        self.assertEqual(self.remotes(), [])

    def test_the_hook_asks_and_the_prompt_names_the_address_and_the_specs_repo(self):
        decision, reason = self.hook(own_scripts(f"python3 specs_remote.py add {self.specs} {URL}"))
        self.assertEqual(decision, "ask")
        self.assertIn("a person's step (specs_remote.py add)", reason)
        self.assertIn(f"origin at {URL} to the specs repo {self.specs}", reason)
        self.assertIn(SCRIPT, reason)

    def test_the_hook_asks_in_every_mode_that_asks_and_denies_where_no_prompt_is_assured(self):
        command = own_scripts(f"python3 specs_remote.py add {self.specs} {URL}")
        for mode in ("auto", "default", "acceptEdits", "plan"):
            self.assertEqual(self.hook(command, mode)[0], "ask", mode)
        for mode in ("bypassPermissions", "dontAsk"):
            self.assertEqual(self.hook(command, mode)[0], "deny", mode)

    def test_the_prompt_says_the_script_refuses_an_address_it_would_not_add(self):
        decision, reason = self.hook(own_scripts(f"python3 specs_remote.py add {self.specs} /srv/specs.git"))
        self.assertEqual(decision, "ask")
        self.assertIn("nothing: the script refuses these words", reason)

    def test_a_look_alike_script_of_the_same_name_is_refused(self):
        other = os.path.join(self.root, "specs_remote.py")
        with open(other, "w", encoding="utf-8") as handle:
            handle.write("print('x')\n")
        decision, reason = self.hook(f"python3 {other} add {self.specs} {URL}")
        self.assertEqual(decision, "deny")
        self.assertIn("look-alike", reason)

    def test_a_grant_serves_once(self):
        asked = self.agent()
        with mock.patch.dict(os.environ, {**self.env, **asked}):
            person_step.write_grant("specs_remote.py", ["add", self.specs, URL], self.root, "x", "t", SESSION)
        code, out = self.step("add", self.specs, URL, env=asked)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.remotes(), [f"origin\t{URL}"])
        subprocess.run(["git", "-C", self.specs, "remote", "remove", "origin"], check=True)
        code, out = self.step("add", self.specs, URL, env=asked)
        self.assertEqual(code, 1, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)
        self.assertEqual(self.remotes(), [])

    def test_a_grant_for_another_address_does_not_serve(self):
        asked = self.agent()
        with mock.patch.dict(os.environ, {**self.env, **asked}):
            person_step.write_grant("specs_remote.py", ["add", self.specs, URL], self.root, "x", "t", SESSION)
        code, out = self.step("add", self.specs, "https://github.com/acme/other.git", env=asked)
        self.assertEqual(code, 1, out)
        self.assertIn("no grant from the app's permission prompt is waiting", out)
        self.assertEqual(self.remotes(), [])


class InAPersonsTerminal(Base):
    """In a person's own terminal the step runs as it always would, with no grant, and refuses what it must."""

    @person_only
    def test_it_adds_origin_with_no_grant(self):
        code, out = self.step("add", self.specs, URL, env=PERSON)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.remotes(), [f"origin\t{URL}"])

    @person_only
    def test_it_takes_the_scp_form_and_an_ssh_address(self):
        for url in ("git@github.com:acme/demo-specs.git", "ssh://git@github.com/acme/demo-specs.git"):
            code, out = self.step("add", self.specs, url, env=PERSON)
            self.assertEqual(code, 0, out)
            subprocess.run(["git", "-C", self.specs, "remote", "remove", "origin"], check=True)

    @person_only
    def test_it_never_changes_or_removes_a_remote_that_is_there(self):
        subprocess.run(["git", "-C", self.specs, "remote", "add", "origin", URL], check=True)
        code, out = self.step("add", self.specs, "https://github.com/acme/other.git", env=PERSON)
        self.assertEqual(code, 2, out)
        self.assertIn("already has a remote (origin)", out)
        self.assertEqual(self.remotes(), [f"origin\t{URL}"])

    def test_it_refuses_an_address_that_is_no_https_or_ssh_one(self):
        for url in ("/srv/specs.git", "../specs.git", "file:///srv/specs.git", "ext::sh -c id", "--upload-pack=x",
                    "https://user:secret@github.com/acme/x.git", "https://github.com/acme/x.git?a=b", "ftp://h/x.git",
                    "https://github.com/acme/x y.git", "https://github.com/$HOME/x.git", ""):
            code, out = self.step("add", self.specs, url, env=PERSON)
            self.assertNotEqual(code, 0, url)
            self.assertEqual(self.remotes(), [], url)
            self.assertIsNotNone(specs_remote.url_problem(url), url)

    def test_it_refuses_look_alike_hosts_newlines_absolute_and_dotdot_paths(self):
        for url in ("https://g\u0456thub.com/o/r.git", "git@g\u0456thub.com:o/r.git", URL + "\n", "git@github.com:o/r.git\n",
                    "git@github.com:/abs/path.git", "git@github.com:../x.git", "https://github.com/../x.git",
                    "https://[::1]/x.git"):
            self.assertIsNotNone(specs_remote.url_problem(url), repr(url))
            code, out = self.step("add", self.specs, url, env=PERSON)
            self.assertNotEqual(code, 0, repr(url))
            self.assertEqual(self.remotes(), [], repr(url))
        self.assertIsNone(specs_remote.url_problem("https://xn--gthub-9ve.com/o/r.git"))

    def test_the_prompt_and_the_script_read_the_words_alike(self):
        folder = self.specs
        for words in (["add", "--", folder, URL], ["add", folder, "--", URL]):
            self.assertEqual(specs_remote.args_of(words), (folder, URL), words)
        for words in (["add", folder], ["add", folder, URL, "x"], ["add", "-x", folder, URL]):
            self.assertIsNone(specs_remote.args_of(words), words)

    def test_it_refuses_the_dash_dash_forms_when_the_prompt_would_not_name_them(self):
        self.assertEqual(specs_remote.args_of(["add", "--", self.specs, URL]), (self.specs, URL))
        decision, reason = self.hook(own_scripts(f"python3 specs_remote.py add -- {self.specs} {URL}"))
        self.assertEqual(decision, "ask")
        self.assertIn(f"origin at {URL} to the specs repo {self.specs}", reason)
        code, out = self.step("add", self.specs, "--", "/srv/x.git", env=PERSON)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.remotes(), [])

    @person_only
    def test_it_refuses_a_folder_that_is_not_a_repo_top(self):
        inner = os.path.join(self.specs, "project")
        os.makedirs(inner)
        for folder in (inner, self.root, os.path.join(self.root, "missing")):
            code, out = self.step("add", folder, URL, env=PERSON)
            self.assertEqual(code, 2, (folder, out))
            self.assertEqual(self.remotes(), [], folder)


class TheGateStillRefusesGitRemoteAdd(Base):
    """The step is not a way for the agent to add a remote itself: the gate refuses every other way in a specs repo."""

    def test_git_remote_add_is_denied_in_a_specs_repo(self):
        for command in (f"git remote add origin {URL}", f"git -C {self.specs} remote add origin {URL}",
                        f"git remote add -f upstream {URL}"):
            decision, reason = self.hook(command)
            self.assertEqual(decision, "deny", command)
            self.assertIn("specs repo: git remote changes the config", reason)

    def test_the_step_is_no_way_through_a_module_form_or_a_second_command(self):
        for command in (f"python3 -m specs_remote add {self.specs} {URL}",
                        own_scripts(f"python3 specs_remote.py add {self.specs} {URL}") + f"; git remote add o {URL}"):
            self.assertNotEqual(self.hook(command)[0], "ask", command)


class TheSkillsUseIt(unittest.TestCase):
    """idea-to-pr names the step, and the step is in person_step.STEPS."""

    def test_the_step_is_registered(self):
        self.assertEqual(person_step.STEPS["specs_remote.py"], ("add",))
        self.assertEqual(person_step.step_of(["python3", "specs_remote.py", "add", "x", URL]),
                         ("specs_remote.py", ["add", "x", URL]))
        self.assertIsNone(person_step.step_of(["python3", "specs_remote.py", "other", "x", URL]))

    def test_check_3_names_the_step(self):
        import preflight_repo
        self.assertIn("specs_remote.py", preflight_repo.add_hint("/specs"))
        self.assertIn(" add /specs ", preflight_repo.add_hint("/specs"))


if __name__ == "__main__":
    unittest.main()
