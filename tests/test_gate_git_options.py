"""Review 2, Carbon 1, 3 and 13b: git's options and git config are read the way git reads them, file tools by every
path key, and an item session runs no difftool, mergetool or filter-branch."""
import json
import os
import tempfile

import test_gate_unread_item as item
import test_loop_gate_blind_spots as base
from helpers import run_script, write
from test_state_integrity import MARKER, StateGateBase

STATE = "status.json is the loop's own state"
REWRITES = "rewrites main"
CANNOT_READ = "with an option the gate cannot read"
HOOKS = "the loop's git hooks may only be changed by a person"
APPROVE = "approve"
PUSH = "what a push with no refspec sends"
DRY = "This is a dry run; nothing leaves this machine."
ITEM_TOOLS = "an item session does not run it"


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
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        sandbox = os.path.realpath(holder.name)
        self.git("init", "-q", "--bare", os.path.join(sandbox, "origin.git"))
        self.git("config", "engineeringloop.dryrun", "true")
        self.git("config", "engineeringloop.sandbox", sandbox)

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


class ItemTools(base.Blind):
    """An item session runs no difftool, mergetool or filter-branch, in any repo; a person's own session does."""

    both = item.ItemSession.both

    def setUp(self):
        """Mark an item session; keep the person's own environment beside it, without the mark."""
        super().setUp()
        key = item.loop_paths.project_key(self.repo)
        write(self.env["ENGINEERING_LOOP_HOME"], "repos.json", json.dumps({"projects": {key: {"specs": self.specs}}}))
        self.person = {**self.env, "ENGINEERING_LOOP_SPECS": "", item.ITEM: ""}
        self.env = {**self.person, item.ITEM: "1"}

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

    def test_an_ordinary_path_key_is_silent(self):
        for tool in ("Write", "Edit"):
            self.assertIsNone(self.raw(tool, {"path": os.path.join(self.repo, "src", "a.py"), "content": "x"}), tool)

    def test_a_path_key_that_is_not_text_is_refused(self):
        for tool in ("Write", "Edit"):
            answer = self.raw(tool, {"path": 5, "content": "x"}) or {}
            self.assertEqual(answer.get("hookSpecificOutput", {}).get("permissionDecision"), "deny", tool)
