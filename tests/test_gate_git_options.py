"""Review 2, Carbon 1, 3 and 13b: git's options and git config are read the way git reads them, file tools by every
path key, and an item session runs no difftool, mergetool or filter-branch."""
import json
import os
import sys
import tempfile
import unittest

import git_help_options
import test_gate_unread_item as item
import test_loop_gate_blind_spots as base
from helpers import SCRIPTS, run_script, write
from test_state_integrity import MARKER, StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_gitargs  # noqa: E402

STATE = "status.json is the loop's own state"
REWRITES = "rewrites main"
CANNOT_READ = "with an option the gate cannot read"
HOOKS = "the loop's git hooks may only be changed by a person"
APPROVE = "approve"
PUSH = "what a push with no refspec sends"
DRY = "This is a dry run; nothing leaves this machine."
ITEM_TOOLS = "an item session does not run it"
DEFAULT_BRANCH = "default branch"


class BundledAndAbbreviated(base.Blind):
    """Carbon 1: a bundled short flag or an abbreviated long one is read as the option it is."""

    def status(self):
        """Return a command that removes the specs repo's status file."""
        return f"rm -f {os.path.join(self.project, 'project', 'status.json')} # rev-parse "

    def test_a_difftool_or_rebase_command_given_by_a_bundle_or_a_prefix_is_judged(self):
        for command in (f'git -C . difftool -yx "{self.status()}" HEAD~1 HEAD',
                        f'git -C . difftool -y --extcm="{self.status()}" HEAD~1 HEAD',
                        f'git difftool --ext "{self.status()}" HEAD~1 HEAD', f'git difftool -gx"{self.status()}"',
                        f'git rebase -qx "{self.status()}" HEAD~1', f'git rebase --exe="{self.status()}" HEAD~1',
                        f'git rebase -ix "{self.status()}" HEAD~1', f'git mergetool -yx "{self.status()}"'):
            self.assertIn(STATE, self.hook(command) or "", command)

    def test_the_spelled_out_controls_are_still_refused(self):
        for command in (f'git -C . difftool -y -x "{self.status()}" HEAD~1 HEAD',
                        f'git rebase --exec "{self.status()}" HEAD~1'):
            self.assertIn(STATE, self.hook(command) or "", command)
        self.assertIn(REWRITES, self.hook("git checkout -B main") or "")

    def test_a_bundled_or_abbreviated_reset_of_the_default_branch_is_refused(self):
        for command in ("git checkout -qB main", "git checkout -fB main", "git checkout -qBmain",
                        "git switch -qC main", "git switch --force-creat main", "git switch --force-c=main",
                        "git switch -fqC main HEAD"):
            self.assertIn(REWRITES, self.hook(command) or "", command)

    def test_an_option_the_command_does_not_have_is_refused_unread(self):
        for command in ("git checkout --force-creat main", "git checkout --force-create main",
                        "git switch --o main", "git branch --zz main", "git rebase --no-zzz main",
                        "git worktree add --zz ../x main"):
            self.assertIn(CANNOT_READ, self.hook(command) or "", command)

    def test_a_bundled_branch_move_or_delete_of_a_loop_branch_is_refused(self):
        self.git("branch", "loop/002-next")
        for command in ("git branch -qD loop/002-next", "git branch --del loop/002-next",
                        "git branch -fqm loop/002-next main", "git branch --mov loop/002-next main"):
            self.assertIn("a loop branch and the default branch move only", self.hook(command) or "", command)

    def test_ordinary_forms_are_silent(self):
        for command in ("git checkout -b loop/002-next", "git checkout -q loop/001-export", "git switch -c x",
                        "git checkout -qb loop/002-next", "git switch --create=y", "git branch --list",
                        "git branch -vv", "git branch --show-current", "git checkout -- README.md",
                        "git checkout -q -- README.md", "git restore --staged src/export.py",
                        "git difftool --tool-help", "git checkout --conflict=merge -- README.md",
                        "git add -A", "git add --all", "git switch --track -c z origin/main",
                        "git checkout -h", "git branch --help", "git rebase --abort"):
            self.assertIsNone(self.hook(command), command)


class ConfigForms(base.Blind):
    """Carbon 3: git config's 2.46 subcommands are read like the older forms."""

    def test_a_set_subcommand_is_judged_like_the_old_form(self):
        for command, says in (("git config set core.hooksPath /tmp/empty", HOOKS),
                              ("git config set --local core.hooksPath x", HOOKS),
                              ("git config unset core.hooksPath", HOOKS),
                              ("git config --add core.hooksPath x", HOOKS),
                              ('git config set alias.x "!gh pr review 1 --approve" && git x', APPROVE),
                              ("git config set remote.origin.push +HEAD:main", PUSH),
                              ("git config set --append remote.origin.push +HEAD:main", PUSH),
                              ("git config unset remote.origin.push", PUSH),
                              ("git config --repl remote.origin.push +HEAD:main", PUSH)):
            self.assertIn(says, self.hook(command) or "", command)

    def dry_run(self):
        """Mark the repository as a dry run whose sandbox holds a local origin."""
        sandbox = os.path.realpath(self.repo)  # the driver's record names this folder; the repo is in it, with its origin
        self.git("init", "-q", "--bare", os.path.join(sandbox, "origin.git"))
        self.git("config", "engineeringloop.dryrun", "true")
        self.git("config", "engineeringloop.sandbox", sandbox)
        os.makedirs(self.env["ENGINEERING_LOOP_HOME"], exist_ok=True)  # the gate reads the driver's record of sandboxes
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json"), "w", encoding="utf-8") as out:
            out.write(json.dumps({sandbox: {"token": "t", "parent": os.path.dirname(sandbox), "lead": "driver"}}))

    def test_a_dry_runs_mark_is_not_lifted_by_a_subcommand(self):
        self.dry_run()
        for command in ("git config unset engineeringloop.dryrun", "git config remove-section engineeringloop",
                        "git config set engineeringloop.dryrun false", "git config --remove-s engineeringloop",
                        "git config rename-section engineeringloop x", "git config edit",
                        "git config set --global x.y z", "git config unset --all engineeringloop.dryrun"):
            self.assertIn(DRY, self.hook(command) or "", command)

    def test_reading_config_is_silent(self):
        self.dry_run()
        for command in ("git config get engineeringloop.dryrun", "git config --get engineeringloop.dryrun",
                        "git config list", "git config -l", "git config get user.name",
                        "git config --list --show-origin"):
            self.assertIsNone(self.hook(command), command)


class ItemBase(base.Blind):
    """An item session, and the person's own session beside it, with the repo known by its saved link."""

    both = item.ItemSession.both

    def setUp(self):
        """Mark an item session; keep the person's own environment beside it, without the mark."""
        super().setUp()
        key = item.loop_paths.project_key(self.repo)
        write(self.env["ENGINEERING_LOOP_HOME"], "repos.json", json.dumps({"projects": {key: {"specs": self.specs}}}))
        self.person = {**self.env, "ENGINEERING_LOOP_SPECS": "", item.ITEM: ""}
        self.env = {**self.person, item.ITEM: "1"}

    def refused(self, command, cwd=None):
        """The command is refused in an item session and silent in a person's own session."""
        self.assertIsNotNone(self.hook(command, cwd=cwd), command)
        self.assertIsNone(self.hook(command, cwd=cwd, env=self.person), command)


class ItemTools(ItemBase):
    """An item session runs no difftool, mergetool or filter-branch, in any repo; a person's own session does."""

    def test_difftool_mergetool_and_filter_branch_are_refused_in_an_item_session(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        for command in ("git difftool HEAD~1 HEAD", "git difftool --tool-help", "git mergetool",
                        f"git -C {self.plain} difftool -y HEAD", f"git -C {self.plain} filter-branch --env-filter x"):
            self.both(command, ITEM_TOOLS)


class PathKey(StateGateBase):
    """Carbon 13b: a file tool is judged by every path key it carries, path as well as file_path."""

    def raw(self, tool, tool_input):
        """Send a hook event with exactly this tool_input and return the parsed answer, or None when silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.repo, "tool_input": tool_input}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def test_a_state_file_named_by_a_path_key_is_refused(self):
        state = os.path.join(self.inner, "status.json")
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            for tool_input in ({"path": state, "old_string": "a", "new_string": "b"},
                               {"filePath": state, "content": "x"}, {"edits": [{"path": state}]},
                               {"file_path": os.path.join(self.repo, "src", "a.py"), "path": state}):
                answer = self.raw(tool, tool_input) or {}
                self.assertIn(MARKER, answer.get("permissionDecisionReason", ""), (tool, tool_input))

    def test_a_hooks_file_named_by_a_paths_file_or_target_key_is_refused(self):
        hook = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        for tool_input in ({"paths": [hook]}, {"file_paths": ["a.txt", hook]}, {"target": hook},
                           {"source_file": hook}, {"edits": [{"targetPaths": [hook]}]}):
            answer = self.raw("Write", {**tool_input, "content": "x"}) or {}
            self.assertEqual(answer.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", tool_input)

    def test_an_ordinary_path_key_is_silent(self):
        for tool in ("Write", "Edit"):
            self.assertIsNone(self.raw(tool, {"path": os.path.join(self.repo, "src", "a.py"), "content": "x"}), tool)
            self.assertIsNone(self.raw(tool, {"paths": ["src/a.py", "README.md"], "target": "src/b.py"}), tool)

    def test_a_path_key_that_is_not_text_is_refused(self):
        for tool in ("Write", "Edit"):
            answer = self.raw(tool, {"path": 5, "content": "x"}) or {}
            self.assertEqual(answer.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", tool)


class ItemSessionConfig(ItemBase):
    """Security round 1: in an item session the config rules and the -c commands are judged in every repo."""

    def test_a_command_run_from_a_git_c_setting_is_refused_in_any_repo(self):
        for command in ("git -c core.fsmonitor='git push --force origin HEAD' status",
                        "git -c core.pager='git push --force origin HEAD' log",
                        "git -c core.sshCommand='sh x' fetch origin",
                        "git -c alias.x='!git push --force origin HEAD' x"):
            self.refused(command, cwd=self.plain)

    def test_a_config_write_is_refused_in_any_repo(self):
        for command in ("git config set core.hooksPath /var/h", "git config include.path ./evil.cfg",
                        "git config core.fsmonitor 'sh x'", "git config core.sshCommand 'sh x'",
                        "git config remote.origin.push +HEAD:main"):
            self.refused(command, cwd=self.plain)
        # round 6 (B2): a write to the account's own config is refused in a person's own session too (the hook cannot
        # tell it from an agent's; the person runs it in their own terminal)
        self.assertIsNotNone(self.hook("git config --global core.pager cat", cwd=self.plain))
        self.assertIsNotNone(self.hook("git config --global core.pager cat", cwd=self.plain, env=self.person))

    def test_a_worktree_made_on_the_default_branch_is_refused(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        self.git("checkout", "-q", "-b", "work", repo=self.plain)
        for command in ("git worktree add -B main ../w", "git worktree add -fB main ../w",
                        "git worktree add --force -B main ../w", "git worktree add ../w -B main",
                        "git worktree add -b main ../w", "git worktree add ../w main",
                        "git worktree add --detach ../w main"):
            self.both(command, DEFAULT_BRANCH, cwd=self.plain)

    def test_ordinary_config_and_worktree_work_in_an_item_session_is_silent(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        for command in ("git config user.name", "git config --get core.hooksPath", "git config set user.email a@b.c",
                        "git -c color.ui=never log -1", "git worktree add -b feature ../w2", "git config -l"):
            self.assertIsNone(self.hook(command, cwd=self.plain), command)


class TablesMatchGit(unittest.TestCase):
    """Security round 1: every option the installed git lists for a command is in the reader's table, with its kind."""

    def test_every_option_git_lists_is_read_with_its_kind(self):
        for command, (letters, names) in gate_gitargs.TABLES.items():
            shorts, longs = git_help_options.help_options(command)
            self.assertTrue(longs, command)
            for letter, kind in shorts.items():
                self.assertEqual(letters.get(letter, (None, None))[1], kind, (command, letter))
            for name, kind in longs.items():
                plain = name[3:] if name.startswith("no-") and name not in names else name
                self.assertIn(plain, names, (command, name))
                if plain == name:
                    self.assertEqual(names[name], kind, (command, name))

    def test_the_options_of_a_newer_git_are_named(self):
        for command, newer in gate_gitargs.NEWER.items():
            for name in newer:
                self.assertIn(name, gate_gitargs.TABLES[command][1], (command, name))


class NoFalseRefusal(base.Blind):
    """Security round 1: an option git has, hidden or newer, is not refused as one the gate cannot read."""

    def test_hidden_and_newer_options_are_read(self):
        for command in ("git rebase -k HEAD~1", "git rebase --keep-empty HEAD~1",
                        "git rebase --trailer 'a: b' HEAD~1", "git worktree add --relative-paths ../w",
                        "git branch --with HEAD", "git add --no-warn-embedded-repo x"):
            self.assertNotIn(CANNOT_READ, self.hook(command) or "", command)


RUNS = "names a command git"
COMMANDS = ("git -c diff.external='sh x' diff HEAD", "git -c core.fsmonitor=./x status",
            "git -c core.fsmonitor=x status",
            "git -c core.editor='sh x' commit --allow-empty", "git -c pager.log='sh x' log -1",
            "git -c interactive.diffFilter='sh x' add -p", "git -c uploadpack.packObjectsHook=x status",
            "git -c sequence.editor='sh x' rebase -i HEAD~1", "git -c gpg.program=x commit --allow-empty -S -m x",
            "git -c core.pager=less log -1", "git --config-env=core.editor=ED status",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor GIT_CONFIG_VALUE_0=x git status",
            "git config core.editor 'sh x'", "git config set pager.log x", "git config --add diff.external x",
            "git config alias.y '!sh x'", "git config set credential.helper store",
            "GIT_EDITOR='sh x' git commit --amend", "env GIT_SSH_COMMAND=x git fetch origin",
            "export GIT_PAGER=less", "EDITOR='sh x' git commit", "export PAGER=less; git log -1",
            "VISUAL=x python3 -c 1", "GIT_EXTERNAL_DIFF=x git diff")
QUIET = ("git -c core.editor=true commit --no-edit", "GIT_EDITOR=true git commit --no-edit",
         "git -c core.pager=cat log -1", "GIT_PAGER=cat git log -1", "git -c core.editor=: status",
         "git config core.editor", "git config --get core.pager", "git -c color.ui=never log -1",
         "git config alias.st status", "PAGER= git log -1", "git config --file a.cfg core.editor 'sh x'",
         "git -c core.fsmonitor=false status")


class CommandSettings(ItemBase):
    """Security round 2: a git setting or variable whose value is a command git runs is refused where config is
    judged, whatever its value; an editor or pager that runs nothing (true, :, cat, empty) passes."""

    def test_a_command_setting_is_refused_in_a_known_repo_and_in_an_item_session(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        for command in COMMANDS:
            self.assertIn(RUNS, self.hook(command, env=self.person) or "", ("K", command))
            self.assertIn(RUNS, self.hook(command, cwd=self.plain) or "", ("IU", command))

    def test_a_command_setting_in_a_persons_unknown_repo_is_not_refused_as_one(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        for command in COMMANDS:
            self.assertNotIn(RUNS, self.hook(command, cwd=self.plain, env=self.person) or "", command)

    def test_an_editor_or_pager_that_runs_nothing_is_silent(self):
        for command in QUIET:
            self.assertIsNone(self.hook(command, env=self.person), ("K", command))
            self.assertIsNone(self.hook(command), ("item", command))

    def test_an_editor_that_runs_nothing_on_an_amend_or_rebase_is_silent_for_a_person_and_refused_in_an_item(self):
        for command, refusal in (("GIT_EDITOR=true git commit --amend --no-edit", "git commit --amend in an item"),
                                 ("git -c core.editor=true rebase --continue", "git rebase in an item session")):
            self.assertIsNone(self.hook(command, env=self.person), ("K", command))
            self.assertIn(refusal, self.hook(command) or "", ("item", command))
