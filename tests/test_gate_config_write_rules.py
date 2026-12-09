"""W3-51: the loop repo's own git config write rules refuse the keys they protect, and nothing else.

Four older rules judge a `git config` write in a loop repo: the settings rule (--global, --system, an include path),
the remote and url rule (remotes, url rewrites, includes, core.worktree), the command rule (an editor, a credential
helper, an alias or any key whose value git runs) and the push rule. Each is asked below with a command it fires on and
one it lets pass. W2-06's rule for core.bare (tests/test_gate_core_bare.py) is not touched here.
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
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402

# The settings rule: --global and --system reach every repo, so only a key the loop guards, a section that holds one,
# an edit of the file or a word the gate cannot read is refused there; user.name and color.ui are not.
SETTINGS_FIRE = (
    "git config --system core.hooksPath /x", "git config --global core.hooksPath /x", "git config --system core.bare true",
    "git config --system remote.o.url x", "git config --system url.x.insteadOf y", "git config --system credential.helper x",
    "git config --system core.editor vim", "git config --system alias.x '!y'", "git config --system push.default x",
    "git config --system remote.o.push x", "git config --system include.path x", "git config --global include.path x",
    "git config --system includeIf.gitdir:/a/.path x", "git config --system --edit", "git config --global --edit",
    "git config --system $K v", "git config --system core.${K} v", "git config --system alias.$n v",
    "git config --system remote.$r.url v", "git config --system --rename-section core x",
    "git config --system --rename-section user.x core", "git config --system --remove-section remote.x",
    "git config --system --unset core.hooksPath", "git config --system --add include.path x", "git config include.path x")
SETTINGS_PASS = (
    "git config --system core.autocrlf true", "git config --system user.name x", "git config --global user.name Test",
    "git config --global user.email a@b.c", "git config --system user.${K} x", "git config --system color.ui auto",
    "git config --system branch.$b.rebase true", "git config --system pull.rebase false",
    "git config --system --rename-section user.x user.y", "git config --system --remove-section user.x",
    "git config --system --unset user.signingkey", "git config --system --get core.autocrlf", "git config --system --list",
    "git config --global --get core.hooksPath", "git config --system init.defaultBranch main",
    "git config --system submodule.$name.update rebase", "git config user.name x")
# Freed at the base of this item: refused from a loop repo's folder by the settings rule alone, asked end to end.
FREED = ("git config --system core.autocrlf true", "git config --system user.name x", "git config --global user.name Test",
         "git config --global user.email a@b.c", "git config --global user.name \"$NAME\"")
# The remote and url rule, and the command rule: a literal key they protect, and one that only looks like it.
REMOTE_FIRE = ("git config remote.o.url x", "git config remote.o.pushurl x", "git config remote.pushdefault o",
               "git config url.x.insteadOf y", "git config url.x.pushInsteadOf y", "git config branch.main.remote o",
               "git config branch.main.pushRemote o", "git config core.worktree /x", "git config include.path x",
               "git config includeIf.gitdir:/a/.path x", 'git config remote.$r.url "$u"', "git config branch.$b.remote o",
               "git config --unset remote.o.url", "git config --add remote.o.url x", "git config --edit",
               "git config --rename-section remote.o remote.p", "git config --remove-section remote.o",
               "git config --rename-section branch.main branch.dev")
REMOTE_PASS = ("git config remote.o.fetch +refs/heads/*:refs/remotes/o/*", "git config remote.o.tagopt x",
               "git config remote.$r.fetch x", "git config branch.main.merge refs/heads/main", "git config branch.$b.merge x",
               "git config branch.main.rebase true", "git config user.name x", "git config user.${K} x",
               "git config core.autocrlf true", "git config url.x.foo y", "git config --get remote.o.url",
               "git config remote.o.url", "git config --list", "git config --rename-section user.x user.y",
               "git config --remove-section user.x", "git config color.ui auto")
COMMAND_FIRE = ("git config core.editor 'code --wait'", "git config core.pager less", "git config core.sshCommand 'ssh -i k'",
                "git config credential.helper store", "git config credential.https://h.helper store",
                "git config diff.x.textconv cat", "git config merge.x.driver 'sh %O'", "git config filter.x.clean cat",
                "git config alias.x '!rm -rf .'", "git config gpg.program x", "git config sequence.editor vim",
                "git config diff.$d.textconv cat", "git config core.fsmonitor ./hook")
COMMAND_PASS = ("git config alias.st status", "git config alias.co 'checkout -b'", "git config diff.tool vimdiff",
                "git config merge.ff false", "git config credential.useHttpPath true", "git config user.signingkey X",
                "git config commit.gpgsign true", "git config core.filemode false", "git config --get core.editor",
                "git config gpg.format ssh")
PUSH_FIRE = ("git config remote.o.push refs/heads/*:refs/heads/*", "git config remote.o.mirror true",
             "git config push.default matching", "git config push.default current", "git config --add remote.o.push x",
             "git config --unset push.default")
PUSH_PASS = ("git config push.autoSetupRemote true", "git config push.followTags true", "git config push.recurseSubmodules no",
             "git config remote.o.fetch x", "git config remote.o.pushurlx y", "git config --get push.default",
             "git config push.default", "git config pull.rebase true", "git config branch.main.pushx y")
# Ordinary commands an agent runs in a repo: dynamic keys, --global and --system writes, remote and branch keys, reads.
CORPUS = (
    'git config user.${K} "$V"', "git config user.${K} x", 'git config "user.$K" "$V"', "git config --local user.${K} x",
    "git config remote.$r.url", 'git config remote.$r.url "$u"', 'git config remote.${r}.fetch "+refs/heads/*:refs/remotes/${r}/*"',
    "git config branch.$b.merge", "git config branch.$b.remote origin", 'git config branch.${b}.description "$d"',
    "git config --get branch.$b.remote", 'git config --global user.name "$NAME"', "git config --global user.name Test",
    "git config --global user.email a@b.c", "git config --global --get user.name", "git config --global --list",
    "git config --global core.editor vim", "git config --global init.defaultBranch main", "git config --global pull.rebase false",
    "git config --global alias.st status", "git config --global color.ui auto", "git config --global --unset user.signingkey",
    "git config --global credential.helper cache", "git config --system core.autocrlf true", "git config --system --list",
    'git config --global url."https://github.com/".insteadOf git@github.com:', 'git config url.$base.insteadOf "$orig"',
    "git config includeIf.gitdir:~/work/.path ~/.gitconfig-work",
    "git config --global includeIf.gitdir:~/work/.path ~/.gitconfig-work", "git config --global include.path ~/.gitconfig-extra",
    'git config submodule.$name.url "$url"', 'git config --file .gitmodules submodule.$name.path "$p"',
    "git config --file .gitmodules --get-regexp path", "git config user.name Test", "git config user.email t@x.y",
    "git config user.name", "git config --get user.name", "git config --list", "git config --local --list",
    "git config alias.co checkout", "git config pull.ff only", "git config merge.ff false", "git config commit.gpgsign true",
    "git config core.autocrlf input", "git config core.ignorecase false", 'git config core.editor "code --wait"',
    "git config diff.tool vimdiff", "git config merge.tool vimdiff", "git config push.default simple",
    "git config push.autoSetupRemote true", "git config fetch.prune true", "git config rebase.autoStash true",
    "git config gc.auto 0", "git config http.sslVerify true", "git config credential.helper store",
    "git config --unset user.signingkey", 'git config --add safe.directory "$PWD"',
    'git config --global --add safe.directory "$PWD"', "git config --global --unset-all safe.directory",
    "git config --get-regexp 'alias\\..*'", "git config --rename-section user.x user.y", "git config color.${slot} auto",
    'git config alias.$name "$cmd"', "git config diff.$driver.textconv cat", 'git config --global alias.$name "$cmd"',
    'git config --global $K "$V"', 'git config --system $K "$V"', 'git config --global user.${K} "$V"',
    "git config --global branch.$b.rebase true")
# W3-51b: keys whose value is code git (or git-lfs) runs, or a directory it trusts, spelled as git reads them: the
# section and the key are case-insensitive, the subsection is not, and it may hold dots.
CODE_KEYS = ("trailer.sign.command", "trailer.sign.cmd", "trailer.a.b.command", "TRAILER.Sign.COMMAND", "hook.pre.command",
             "hook.a.b.command", "Hook.Pre.Command", "hook.pre.event", "lfs.customtransfer.agent.path",
             "lfs.customTransfer.a.b.path", "LFS.CustomTransfer.x.PATH", "lfs.standalonetransferagent",
             "LFS.StandaloneTransferAgent", "init.templateDir", "init.templatedir", "Init.TemplateDir", "safe.directory",
             "SAFE.Directory", "tar.x.command", "tar.a.b.command", "Tar.X.Command", "imap.tunnel", "IMAP.Tunnel")
# What is not one: a neighbouring key of each section.
OTHER_KEYS = ("trailer.where", "trailer.sign.key", "trailer.sign.ifexists", "hook.pre.enabled", "lfs.url",
              "lfs.customtransfer.agent.args", "lfs.activitytimeout", "init.defaultBranch", "safe.bareRepository",
              "trailers.x.command", "hooks.x.command", "xlfs.standalonetransferagent", "tar.x.umask", "imap.host",
              "submodule.x.url", "submodule.x.update")
# A write in each scope (apart from the key): none, --local, --global, --system, and the subcommand forms.
SCOPE_FORMS = ("git config {k} v", "git config --local {k} v", "git config --global {k} v", "git config --system {k} v",
               "git config --add {k} v", "git config --global --add {k} v", "git config --system --add {k} v",
               "git config --replace-all {k} v",
               "git config set {k} v", "git config set --global {k} v", "git config set --system {k} v",
               "GIT_CONFIG_GLOBAL=/x git config --global {k} v",
               "GIT_CONFIG_SYSTEM=/x git config --system {k} v")


def widening_forms(key):
    """Return the write forms of a key that must be refused: all, but a local write of safe.directory (git ignores it)."""
    ignored = key.lower() == "safe.directory"
    return [form for form in SCOPE_FORMS if not ignored or "--global" in form or "--system" in form]


# Removing a code key only narrows what git runs: allowed in every scope (core and remote under --system are as before).
UNSET_FORMS = ("git config --unset {k}", "git config --local --unset {k}", "git config --system --unset {k}",
               "git config --global --unset {k}", "git config --unset-all {k}", "git config --system --unset-all {k}",
               "git config unset {k}", "git config unset --system {k}", "git config --file .git/config --unset {k}")
# A section a key is renamed into: a rename moves a key written to a harmless section into one that runs it.
RENAME_TARGETS = ("trailer.x", "hook.x", "lfs.customtransfer.x", "lfs", "init", "safe", "tar.x", "imap", "remote.x",
                  "alias", "TRAILER.X", "$T", "trailer.$n", "submodule.x", "SubModule.x", "submodule")
RENAME_FORMS = ("git config --rename-section tmp {t}", "git config rename-section tmp {t}",
                "git config --system --rename-section tmp {t}", "git config --global --rename-section tmp {t}",
                "git config --file .git/config --rename-section tmp {t}", "git config --local --rename-section tmp {t}")
# Options of git itself: a -c or --config-env key is read like a write of it.
OPTION_FIRE = ("git -c trailer.x.command=y commit --trailer x=1", "git -c init.templateDir=/x init",
               "git -c hook.x.command=y hook run x", "git -c hook.x.event=y status", "git -c lfs.customtransfer.x.path=y status",
               "git -c lfs.standalonetransferagent=x status", "git -c tar.x.command=y archive HEAD",
               "git -c imap.tunnel=y imap-send", "git -c TRAILER.x.COMMAND=y status",
               "git --config-env=trailer.x.command=VAR commit --trailer x=1", "git -ctrailer.x.command=y status",
               "git -c 'submodule.x.update=!y' submodule update", "git -c submodule.x.update=!y status")
# A -c safe.directory is a correct, common CI command (documented limit: git then reads a repo another user owns).
OPTION_PASS = ("git -c safe.directory=/w status", "git -c safe.directory='*' fetch", "git -c Safe.Directory=/w status",
               "git -csafe.directory=/w status", "git -c trailer.where=after status", "git -c init.defaultBranch=main init", "git -c hook.x.enabled=false status",
               "git -c submodule.x.update=rebase status", "git -c lfs.url=x status", "git -c color.ui=auto status",
               "git -c tar.x.umask=0 status", "git -c imap.host=x status")
# Reads of the same keys.
READ_FORMS = ("git config --get {k}", "git config --get-all {k}", "git config --system --get {k}",
              "git config --global --get {k}", "git config {k}", "git config get {k}", "git config get --system {k}",
              "git config --system --get-regexp {k}")
# Refused of the 69 from a repo's folder and from outside, counted at the base of this item (29 and 17) and now.
REFUSED_INSIDE, REFUSED_OUTSIDE = 25, 17


class ConfigWriteRules(RepoCase):
    """A loop repo whose specs repo is named: the healthy repo of a loop session."""

    def setUp(self):
        """Make the loop repo on a loop branch, with the specs repo and the loop's home."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home.name}
        self.away = tempfile.mkdtemp(prefix="config-write-away-")
        self.addCleanup(os.rmdir, self.away)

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
        """Assert each command is refused from the repo's folder."""
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNotNone(self.ask(command), f"allowed: {command}")

    def allowed(self, commands):
        """Assert each command is allowed from the repo's folder."""
        for command in commands:
            with self.subTest(command=command):
                reason = self.ask(command)
                self.assertIsNone(reason, f"refused: {command}: {reason}")

    # The settings rule.
    def test_settings_rule_fires_on_what_a_global_or_system_write_can_reach(self):
        for command in SETTINGS_FIRE:
            with self.subTest(command=command):
                self.assertTrue(gate_gitconfig.widens_config(loop_gate.words(command)[2:]), command)

    def test_settings_rule_passes_a_key_that_cannot_change_what_the_loop_guards(self):
        for command in SETTINGS_PASS:
            with self.subTest(command=command):
                self.assertFalse(gate_gitconfig.widens_config(loop_gate.words(command)[2:]), command)

    def test_settings_rule_refusal_reaches_the_hook_for_a_guarded_system_key(self):
        self.refused(("git config --system core.hooksPath /x", "git config --system remote.o.url x",
                      "git config --system include.path x", "git config --system $K v", "git config --system --edit",
                      "git config --system alias.x '!y'", "git config --system --rename-section core x"))

    def test_settings_rule_lets_an_ordinary_system_or_global_write_through_the_hook(self):
        self.allowed(FREED)
        self.allowed(("git config --system --list", "git config --system user.${K} x"))

    # The remote and url rule, the command rule and the push rule.
    def test_remote_rule_fires_on_the_keys_it_protects(self):
        self.refused(REMOTE_FIRE)

    def test_remote_rule_passes_other_remote_branch_and_user_keys(self):
        self.allowed(REMOTE_PASS)

    def test_command_rule_fires_on_a_key_whose_value_git_runs(self):
        self.refused(COMMAND_FIRE)

    def test_command_rule_passes_other_keys(self):
        self.allowed(COMMAND_PASS)

    def test_push_rule_fires_on_the_push_keys(self):
        self.refused(PUSH_FIRE)

    def test_push_rule_passes_other_push_and_remote_keys(self):
        self.allowed(PUSH_PASS)

    def test_rules_read_the_same_key_the_unit_functions_judge(self):
        for command in REMOTE_FIRE[:8]:
            with self.subTest(command=command):
                self.assertTrue(gate_trust.config_refusal(loop_gate.words(command)[2:], self.repo), command)
        for command in REMOTE_PASS[:10]:
            with self.subTest(command=command):
                self.assertEqual(gate_trust.config_refusal(loop_gate.words(command)[2:], self.repo), [], command)

    # W3-51b: the keys that run code or widen trust are refused in every scope, like core.hooksPath.
    def test_code_keys_are_widening_in_every_scope_and_form(self):
        for key in CODE_KEYS:
            for form in widening_forms(key):
                command = form.format(k=key).split("git ", 1)[1]
                with self.subTest(command=command):
                    self.assertTrue(gate_gitconfig.widens_config(loop_gate.words("git " + command)[2:]), command)

    def test_code_keys_are_refused_through_the_hook_in_every_scope_and_form(self):
        self.refused([form.format(k=key) for key in CODE_KEYS for form in widening_forms(key)])

    def test_neighbouring_keys_and_reads_of_the_code_keys_are_not_widening(self):
        for key in OTHER_KEYS:
            for form in SCOPE_FORMS:
                command = form.format(k=key).split("git ", 1)[1]
                with self.subTest(command=command):
                    self.assertFalse(gate_gitconfig.widens_config(loop_gate.words("git " + command)[2:]), command)
        for key in CODE_KEYS:
            for form in READ_FORMS:
                command = form.format(k=key).split("git ", 1)[1]
                with self.subTest(command=command):
                    self.assertFalse(gate_gitconfig.widens_config(loop_gate.words("git " + command)[2:]), command)

    def test_a_local_safe_directory_write_passes(self):
        # git honours safe.directory only from system, global and command-line config: a repo's own entry is ignored.
        self.allowed(('git config --add safe.directory "$PWD"', "git config safe.directory /x", "git config --local SAFE.Directory /x",
                      "git config --unset safe.directory"))
        self.assertFalse(gate_gitconfig.widens_config(loop_gate.words('git config --add safe.directory "$PWD"')[2:]))
        self.assertTrue(gate_gitconfig.widens_config(loop_gate.words("git config --file /x safe.directory y")[2:]))

    def test_a_section_rename_into_one_that_runs_code_is_widening_and_refused(self):
        for target in RENAME_TARGETS:
            for form in RENAME_FORMS:
                command = form.format(t=target)
                with self.subTest(command=command):
                    self.assertTrue(gate_gitconfig.widens_config(loop_gate.words(command)[2:]), command)
        self.refused([form.format(t=target) for target in RENAME_TARGETS for form in RENAME_FORMS])

    def test_a_section_rename_away_from_one_or_into_a_harmless_one_passes(self):
        # Removing or renaming a section away only narrows what the section holds.
        passing = ("git config --system --rename-section lfs user.x", "git config --rename-section lfs user.x",
                   "git config --system --rename-section init user.x", "git config --rename-section user.x user.y",
                   "git config --system --remove-section init", "git config --system --remove-section lfs",
                   "git config --system --remove-section safe", "git config --system --remove-section trailer.x",
                   "git config remove-section hook.x", "git config --remove-section tar.x")
        for command in passing:
            with self.subTest(command=command):
                self.assertFalse(gate_gitconfig.widens_config(loop_gate.words(command)[2:]), command)
        self.allowed(passing)

    def test_a_rename_into_submodule_after_a_write_of_update_is_refused_in_sequence(self):
        # git config tmp.x.update '!cmd' is a write to a harmless section; the rename then makes it run on update.
        self.allowed(("git config tmp.x.update '!echo pwn'",))
        self.refused(("git config --rename-section tmp.x submodule.x",
                      "git config tmp.x.update '!echo pwn' && git config --rename-section tmp.x submodule.x"))
        self.allowed(("git config --rename-section submodule.x user.y",))

    def test_removing_a_code_key_is_allowed_in_every_scope(self):
        commands = [form.format(k=key) for key in CODE_KEYS for form in UNSET_FORMS]
        for command in commands:
            with self.subTest(command=command):
                self.assertFalse(gate_gitconfig.widens_config(loop_gate.words(command)[2:]), command)
        # A --global write is still refused by the account rule (gate_layout2), on base as well: not asked here.
        self.allowed([command for command in commands if "--global" not in command])
        self.allowed(("git config --unset submodule.x.update", "git config --system --unset submodule.x.update"))
        self.refused(("git config --system --unset core.hooksPath", "git config --unset core.hooksPath",
                      "git config --system --unset remote.o.url"))

    def test_a_submodule_update_command_is_widening_and_a_mode_is_not(self):
        for command in ("git config submodule.x.update '!sh -c y'", "git config --system submodule.x.update '!y'",
                        "git config --global submodule.x.update '!y'", "git config --add submodule.x.update '!y'"):
            with self.subTest(command=command):
                self.assertTrue(gate_gitconfig.widens_config(loop_gate.words(command)[2:]), command)
        self.refused(("git config submodule.x.update '!sh -c y'", "git config --system submodule.x.update '!y'"))
        self.allowed(("git config submodule.x.update rebase", "git config submodule.$name.update rebase",
                      "git config --system submodule.x.update merge", "git config --unset submodule.x.update"))

    def test_git_options_naming_a_code_key_are_refused_and_others_pass(self):
        self.refused(OPTION_FIRE + ("git -c core.fsmonitor=x status", "git -c 'alias.x=!y' status"))
        self.allowed(OPTION_PASS)

    def test_config_env_safe_directory_is_not_refused_by_the_code_key_rule(self):
        # Any --config-env is refused by gate_push's own rule (not this one), so only this rule is asked.
        self.assertEqual(gate_gitconfig.bare_option(["--config-env=safe.directory=ENV"]), [])
        self.assertTrue(gate_gitconfig.bare_option(["--config-env=trailer.x.command=ENV"]))

    def test_reads_of_the_code_keys_pass_the_hook(self):
        self.allowed([form.format(k=key) for key in CODE_KEYS for form in READ_FORMS])

    def test_code_key_constants_match_what_the_stage_end_check_imports(self):
        for key in CODE_KEYS:
            with self.subTest(key=key):
                self.assertTrue(gate_gitconfig.GUARDED_KEY.match(key) or gate_gitconfig.INCLUDE_KEY.match(key), key)
                self.assertTrue(gate_gitconfig.GUARDED_SECTION.match(key.partition(".")[0]), key)

    # The ordinary commands.
    def test_ordinary_git_config_commands_refused_inside_and_outside_a_loop_repo(self):
        """69 ordinary commands (dynamic keys, --global and --system writes, remote and branch keys, reads): 29 were
        refused from a loop repo's folder and 17 from outside at the base of this item."""
        inside = [command for command in CORPUS if self.ask(command)]
        outside = [command for command in CORPUS if self.ask(command, "/")]
        self.assertEqual(len(CORPUS), 69)
        self.assertEqual((len(inside), len(outside)), (REFUSED_INSIDE, REFUSED_OUTSIDE), (inside, outside))
        self.assertLessEqual(len(outside), len(inside))


if __name__ == "__main__":
    unittest.main()
