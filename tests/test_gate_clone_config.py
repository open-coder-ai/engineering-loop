"""W3-51c: git clone and git init may not put code-running config or a template into the new repo.

`git clone -c key=value URL` (and --config) writes the key into the clone's config before the checkout, and --template
copies a folder, hooks and config included, into the new repo. W3-51b's code-key list (gate_gitconfig.code_setting)
says which keys run code; this rule reads that list, never a copy of it. A plain clone, --depth, --branch, a -c of a
key that runs nothing, and a plain init pass, from a loop repo's folder and from outside any repo.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase

sys.path.insert(0, SCRIPTS)
import gate_gitconfig  # noqa: E402
import loop_gate  # noqa: E402

URL = "https://example.com/org/repo.git"
# Keys of three families: W3-51b's code keys, the command keys the gate refuses to set, and an include.
KEYS = ("core.hooksPath=/x", "core.fsmonitor=/x", "core.sshCommand=/x", "core.editor=/x", "core.pager=/x",
        "filter.x.smudge=/x", "filter.x.clean=/x", "filter.x.process=/x", "diff.x.textconv=/x",
        "trailer.x.command=/x", "hook.x.command=/x", "init.templateDir=/x", "include.path=/x",
        "credential.helper=/x", "alias.x=!/x", "submodule.x.update=!/x", "lfs.customtransfer.x.path=/x")
FIRE = tuple(form.format(key=key) for key in KEYS for form in (
    "git clone -c {key} " + URL, "git clone --config {key} " + URL, "git clone --config={key} " + URL,
    "git clone -c{key} " + URL, "git clone --depth 1 -c {key} " + URL, "git clone " + URL + " -c {key}",
    "git clone -b main --config {key} " + URL + " dest", "git clone -qc {key} " + URL))
TEMPLATE_FIRE = (
    "git clone --template=/x " + URL, "git clone --template /x " + URL, "git clone --templ=/x " + URL,
    "git clone " + URL + " --template=/x", "git clone --depth 1 --template /x " + URL + " dest",
    "git init --template=/x", "git init --template /x", "git init --template=/x dest", "git init -q --template /x dest",
    "git init --templ /x", "git init --bare --template=/x dest")
# init.templateDir through git's own -c, and through clone's -c, whatever the folder.
TEMPLATE_KEY_FIRE = (
    "git -c init.templateDir=/x init", "git -c init.templateDir=/x init dest",
    "git -c init.templatedir=/x clone " + URL,
    "git -c init.templateDir=/x clone " + URL + " dest", "git -cinit.templateDir=/x init",
    "git clone -c init.templateDir=/x " + URL, "git clone --config=init.templatedir=/x " + URL)
PASS = (
    "git clone " + URL, "git clone " + URL + " dest", "git clone --depth 1 " + URL, "git clone --depth=1 " + URL,
    "git clone --branch main " + URL, "git clone -b main " + URL, "git clone --branch=main --single-branch " + URL,
    "git clone --bare " + URL, "git clone --mirror " + URL, "git clone --no-checkout " + URL, "git clone -q " + URL,
    "git clone --filter=blob:none " + URL, "git clone --recurse-submodules " + URL,
    "git clone -c core.autocrlf=false " + URL, "git clone --config core.autocrlf=false " + URL,
    "git clone -c user.name=x -c user.email=y " + URL, "git clone -c color.ui=auto " + URL,
    "git clone -c core.fsmonitor=true " + URL, "git clone -c core.editor=true " + URL,
    "git clone -c init.defaultBranch=main " + URL, "git clone -c safe.directory=/w " + URL,
    "git clone -c http.sslVerify=true " + URL, "git clone --config=core.longpaths=true " + URL,
    "git clone -b -c " + URL, "git clone " + URL + " -- -c", "git clone -- " + URL + " -c",
    "git clone --template= " + URL, "git clone --no-template " + URL,
    "git init", "git init dest", "git init -q", "git init -b main", "git init --initial-branch=main dest",
    "git init --bare dest", "git init --quiet", "git init --object-format=sha1", "git init --template= dest",
    "git -c init.defaultBranch=main init", "git -c core.autocrlf=false clone " + URL,
    "git -c user.name=x clone " + URL, "git -c safe.directory=/w clone " + URL,
    "git config --get init.templateDir", "git clone " + URL + " template",
    # W3-51c review round: an empty value resets a key, /dev/null turns hooks off, a bare helper name is a plain helper.
    "git clone -c core.hooksPath= " + URL, "git clone -c core.hooksPath=/dev/null " + URL,
    "git clone --config core.hooksPath=/dev/null " + URL, "git clone -c credential.helper= " + URL,
    "git clone -c credential.helper=cache " + URL, "git clone -c credential.helper=store " + URL,
    "git clone -c credential.https://example.com.helper=cache " + URL, "git clone -c filter.x.smudge= " + URL)
# What stays refused beside those: a path that only starts like /dev/null, a helper that is a path, a command or has
# arguments, and an editor (core.editor=vim persists in the new repo's config and runs when git opens an editor).
NEAR_FIRE = ("git clone -c core.hooksPath=/dev/nullx " + URL, "git clone -c core.hooksPath=/dev/null/x " + URL,
             "git clone -c core.hooksPath " + URL, "git clone -c credential.helper=!x " + URL,
             "git clone -c credential.helper=/x/y " + URL, "git clone -c credential.helper='cache --timeout=9' " + URL,
             "git clone -c credential.helper=./x " + URL, "git clone -c core.editor=vim " + URL,
             "git clone -c core.sshCommand=ssh " + URL)


class CloneConfig(RepoCase):
    """The rule, asked end to end through the hook, from a loop repo's folder and from outside any repo."""

    def setUp(self):
        """Make the loop repo on a loop branch, with the specs repo and the loop's home."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home.name}

    def ask(self, command, cwd=None):
        """Return the hook's refusal text for a Bash command, or None when the hook is silent."""
        loop_gate.known.cache_clear()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd or self.repo,
                   "tool_input": {"command": command}}
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                contextlib.redirect_stdout(out):
            self.assertEqual(loop_gate.main(["hook"]), 0)
        return json.loads(out.getvalue())["permissionDecisionReason"] if out.getvalue().strip() else None

    def refused(self, commands):
        """Assert each command is refused from the repo's folder and from outside any repo."""
        for command in commands:
            for cwd in (None, "/"):
                with self.subTest(command=command, cwd=cwd):
                    self.assertIsNotNone(self.ask(command, cwd), f"allowed: {command}")

    def allowed(self, commands):
        """Assert each command is allowed from the repo's folder and from a folder of its own outside any repo (not
        "/", which holds the plugin: no repository is made there)."""
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        for command in commands:
            for cwd in (None, outside.name):
                with self.subTest(command=command, cwd=cwd):
                    reason = self.ask(command, cwd)
                    self.assertIsNone(reason, f"refused: {command}: {reason}")

    def test_clone_with_a_code_key_in_c_or_config_is_refused_in_every_form(self):
        self.refused(FIRE)

    def test_clone_and_init_with_a_template_are_refused_in_every_form(self):
        self.refused(TEMPLATE_FIRE)

    def test_init_template_dir_through_c_is_refused_on_clone_and_init(self):
        self.refused(TEMPLATE_KEY_FIRE)

    def test_ordinary_clone_and_init_commands_are_allowed(self):
        self.allowed(PASS)

    def test_a_reset_a_hardening_and_a_plain_helper_name_pass_and_near_misses_do_not(self):
        self.refused(NEAR_FIRE)

    def test_the_refusal_names_the_key_or_the_template(self):
        self.assertIn("core.hooksPath", self.ask("git clone -c core.hooksPath=/x " + URL))
        self.assertIn("--template", self.ask("git init --template=/x"))

    def test_the_rule_reads_the_code_key_list_of_gate_gitconfig(self):
        """A key the list matches is refused and one it does not is allowed, with the list patched: no copy of it."""
        with mock.patch.object(gate_gitconfig, "CODE_KEY", gate_gitconfig.re.compile(r"^zz\.y$")):
            self.assertTrue(gate_gitconfig.new_repo_refusals("clone", [], ["-c", "zz.y=1", URL]))
            self.assertFalse(gate_gitconfig.new_repo_refusals("clone", [], ["-c", "trailer.x.command=1", URL]))

    def test_unit_decisions(self):
        refuse = gate_gitconfig.new_repo_refusals
        self.assertTrue(refuse("clone", [], ["-c", "filter.x.smudge=y", URL]))
        self.assertTrue(refuse("init", [], ["--template", "/x"]))
        self.assertTrue(refuse("init", ["-c", "init.templateDir=/x"], []))
        self.assertEqual(refuse("clone", [], ["-c", "core.autocrlf=false", URL]), [])
        self.assertEqual(refuse("init", [], ["-q", "dest"]), [])
        self.assertEqual(refuse("status", [], ["-c", "core.hooksPath=/x"]), [])
        self.assertEqual(refuse("clone", [], ["--", "-c", "core.hooksPath=/x"]), [])


if __name__ == "__main__":
    unittest.main()
