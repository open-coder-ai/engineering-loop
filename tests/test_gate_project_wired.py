"""Tests that loop_gate itself applies the project branch rule (gate_project, gate_project_gh), on a loop branch and
in a lead session on the default branch, and that the ordinary commands of C3b's pass tables get no refusal from it."""
import json
import os
import shlex
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_gate_project import ALLOWED_GH, ALLOWED_ON_LOOP
from test_gate_project_round2 import ORDINARY_GH, ORDINARY_GIT
from test_gate_project_round4 import ORDINARY_SETTINGS
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_options  # noqa: E402
import gate_project_wire  # noqa: E402
import loop_gate  # noqa: E402

STEP = "project_step.py run"  # every refusal of the project branch rule names the step
BRANCH = "loop/001-export"


class Wired(StateGateBase):
    """A known repo on loop/001-export with an origin that holds main, project/alpha and the loop branch."""

    def setUp(self):
        super().setUp()
        origin = tempfile.TemporaryDirectory()
        self.addCleanup(origin.cleanup)
        self.origin = os.path.realpath(origin.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.origin)
        self.git("remote", "add", "origin", self.origin)
        self.git("branch", "project/alpha", "main")
        self.git("push", "-q", "origin", "main", "project/alpha", BRANCH)
        self.git("fetch", "-q", "origin")

    def moved(self, command, cwd=None):
        """Return the project branch rule's refusals among the gate's findings for a command."""
        return [finding for finding in self.refusals(command, cwd) if STEP in str(finding)]

    def refused(self, command, cwd=None):
        self.assertTrue(self.moved(command, cwd), command)

    def passes(self, command, cwd=None):
        self.assertEqual(self.moved(command, cwd), [], command)

    def hook(self, command, tool="Bash", session="s", **env):
        """Send one pre-tool hook event to loop_gate.py hook and return its answer, or None when it is silent."""
        payload = {"session_id": session, "cwd": self.repo, "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, **env}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None


class GitWired(Wired):
    """The git half: each move of a project branch is refused by the hook's own judge, its neighbour passes."""

    def test_a_move_of_a_project_branch_is_refused_and_the_same_move_of_a_loop_branch_passes(self):
        for refused, passing in (
                ("git push origin HEAD:project/alpha", f"git push origin HEAD:{BRANCH}"),
                ("git push origin HEAD:refs/heads/project/alpha", f"git push origin {BRANCH}"),
                ("git update-ref refs/heads/project/alpha HEAD", f"git update-ref refs/heads/{BRANCH} HEAD"),
                ("git branch -f project/alpha HEAD", "git branch -f loop/002-next HEAD"),
                ("git branch -D project/alpha", "git branch -D loop/002-next"),
                ("git checkout -B project/alpha", "git checkout -B loop/002-next"),
                ("git fetch origin main:project/alpha", "git fetch origin project/alpha"),
                ("git send-pack origin HEAD:project/alpha", "git ls-remote origin")):
            self.refused(refused)
            self.passes(passing)
        answer = self.hook("git push origin HEAD:project/alpha")
        self.assertIn(STEP, answer["permissionDecisionReason"])

    def test_a_commit_or_merge_on_the_project_branch_is_refused_in_the_folder_git_dash_C_names(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        self.passes("git merge main")
        self.passes(f"git -C {self.repo} merge main", outside.name)
        self.git("checkout", "-q", "project/alpha")
        for command in ("git commit -m x", "git merge main", "git cherry-pick main", "git reset --hard main",
                        "git pull", "git rebase main"):
            self.refused(command)
            self.refused(f"git -C {self.repo} {command[4:]}", outside.name)
        for command in ("git log", "git merge --abort", "git reset -- README.md", f"git checkout {BRANCH}"):
            self.passes(command)

    def test_a_command_after_a_switch_in_the_same_line_is_judged_on_the_branch_switched_to(self):
        self.refused("git checkout project/alpha && git commit -m x")
        self.refused("git switch project/alpha; git merge main")
        self.passes("git checkout project/alpha && git log")
        self.passes("git checkout -b loop/002-next && git commit -m x")

    def test_the_rule_holds_in_a_lead_session_on_the_default_branch(self):
        self.git("checkout", "-q", "main")
        self.refused("git push origin main:project/alpha")
        self.refused("git branch -f project/alpha main")
        self.refused("git checkout project/alpha && git merge loop/001-export")
        self.passes("git fetch origin")
        self.passes("git log project/alpha")

    def test_a_stored_alias_is_resolved_before_the_rule_reads_the_command(self):
        self.git("config", "alias.mv2", "branch -f project/alpha")
        self.git("config", "alias.st", "status -s")
        self.refused("git mv2 HEAD")
        self.passes("git st")

    def test_an_external_git_subcommand_is_refused_and_gits_own_pass(self):
        for command in ("git foo", "git foo --bar x", "git-foo x", "git flow feature start x"):
            found = self.moved(command)
            self.assertTrue(any("external subcommand" in item for item in found), (command, found))
        for command in ("git status", "git lfs status", "git-status", "git stash list", "git version"):
            self.passes(command)

    def test_push_reads_repo_as_git_does(self):
        self.assertEqual(gate_options.push_refspecs(["--repo=x", "origin"]), [])
        self.assertEqual(gate_options.push_refspecs(["--repo", "x", "origin", "HEAD:main"]), ["HEAD:main"])
        self.assertEqual(gate_options.push_refspecs(["origin", "loop/x"]), ["loop/x"])
        self.assertEqual(gate_options.push_beside_repo(["--repo=origin", "+HEAD:main"]), ["+HEAD:main"])
        self.git("config", "push.default", "matching")
        found = self.refusals("git push --repo=x origin")  # no refspec: the push settings say what is sent
        self.assertTrue(any("matching" in str(item) for item in found), found)
        self.git("checkout", "-q", "project/alpha")
        self.git("config", "push.default", "current")
        self.refused("git push --repo=x origin")
        self.git("checkout", "-q", BRANCH)
        self.passes(f"git push --repo=x origin {BRANCH}")
        self.passes("git push --repo=x origin")


class StoredSettings(Wired):
    """A setting that can redirect a ref write: its write is refused, and a stored one is read."""

    def test_a_config_write_of_a_redirecting_key_is_refused_on_every_branch(self):
        refused = ("git config sequence.editor ./ed.sh", "git config core.editor ./ed.sh",
                   "git config rebase.instructionFormat '%s%nupdate-ref refs/heads/project/alpha'",
                   "git config core.hooksPath hooks", "git config alias.co checkout",
                   "git config url.https://x/.insteadOf https://y/", "git config include.path ../extra.cfg",
                   "git config rebase.updateRefs true", "git config --unset rebase.updateRefs",
                   "git config --add remote.origin.fetch +refs/heads/*:refs/heads/*",
                   "git config branch.loop/001-export.merge refs/heads/project/alpha",
                   "git config --unset-all remote.origin.fetch", "git config --global sequence.editor ./ed.sh",
                   "git config --edit", "git config --remove-section remote.origin",
                   "git config --rename-section alias other", "git config set sequence.editor ./ed.sh")
        passing = ("git config user.name x", "git config --get remote.origin.url", "git config sequence.editor true",
                   "git config --get sequence.editor", "git config --list", "git config core.autocrlf false",
                   "git config -f other.cfg alias.co checkout", "git config --unset sequence.editor")
        for place in (BRANCH, "main"):
            self.git("checkout", "-q", place)
            for command in refused:  # on a loop branch an older config rule may answer first; on main only this one
                self.assertTrue(self.refusals(command), (place, command))
                self.assertTrue(place == BRANCH or self.moved(command), (place, command))
            for command in passing:
                self.passes(command)

    def test_only_the_last_file_of_a_config_command_is_read_as_a_path(self):
        own = os.path.join(self.repo, ".git", "config")
        self.passes(f"git config --file {own} --file decoy.cfg user.name x")
        self.passes(f"git config -f {own} -f decoy.cfg --list")
        self.refused(f"git config --file decoy.cfg --file {own} alias.co checkout")
        self.refused(f"git config --file {own} user.name x")  # a path inside a git folder, read or written

    def test_a_stored_editor_refuses_an_interactive_rebase_and_no_other(self):
        self.git("checkout", "-q", "main")
        self.passes("git rebase -i project/alpha")
        self.git("config", "sequence.editor", "./ed.sh")
        for command in ("git rebase -i project/alpha", "git rebase --interactive HEAD~1", "git rebase --edit-todo",
                        "git pull --rebase=interactive"):
            self.refused(command)
        for command in ("git rebase project/alpha", "git pull --no-rebase", "git pull", "git rebase --abort",
                        "git -c sequence.editor=true rebase -i project/alpha", "git commit -m x"):
            self.passes(command)
        self.git("config", "pull.rebase", "interactive")
        self.refused("git pull")
        self.passes("git pull --no-rebase")

    def test_a_stored_instruction_format_refuses_every_rebase(self):
        self.git("checkout", "-q", "main")
        self.git("config", "rebase.instructionFormat", "%s%nupdate-ref refs/heads/project/alpha")
        for command in ("git rebase project/alpha", "git rebase -i HEAD~1", "git pull --rebase"):
            self.refused(command)
        for command in ("git pull --no-rebase", "git merge project/alpha", "git rebase --abort"):
            self.passes(command)

    def test_state_of_reads_the_stored_settings_a_rebase_uses(self):
        import gate_project
        self.assertEqual(gate_project.state_of(self.repo).stored, ())
        self.git("config", "core.editor", "vim")
        self.git("config", "branch.loop/001-export.rebase", "true")
        self.assertEqual(dict(gate_project.state_of(self.repo).stored),
                         {"core.editor": "vim", "branch.loop/001-export.rebase": "true"})


class GhWired(Wired):
    """The gh half: a merge or a ref write is refused, a file a value names is read from the command's folder."""

    def test_a_merge_and_a_ref_write_are_refused_and_reads_pass(self):
        for command in ("gh pr merge 5 --squash", "gh pr update-branch 5", "gh api -X PUT repos/o/r/pulls/5/merge",
                        "gh api repos/o/r/merges -f base=project/alpha -f head=x",
                        "gh api -X PATCH repos/o/r/git/refs/heads/project/alpha -f sha=x", "gh co 5",
                        "gh repo sync --branch project/alpha"):
            self.refused(command)
        for command in ("gh pr view 5", "gh pr list", "gh api repos/o/r/pulls/5", "gh pr checkout 5 --detach",
                        f"gh api -X PATCH repos/o/r/git/refs/heads/{BRANCH} -f sha=x"):
            self.passes(command)
        self.git("checkout", "-q", "main")
        self.refused("gh pr merge 5 --squash")
        self.passes("gh pr view 5")

    def test_the_final_pull_request_from_a_pushed_project_branch_still_passes_the_project_rule(self):
        self.git("checkout", "-q", "project/alpha")
        for command in ("gh pr create --base main --head project/alpha --title 'Project: demo' --body b",
                        "gh pr create --base main --fill"):  # the tip is origin's: gh pushes nothing
            self.passes(command)
        write(self.repo, "later.txt", "x\n")
        self.commit("later")
        self.refused("gh pr create --base main --fill")  # gh would push the project branch
        self.passes("gh pr create --base main --head project/alpha --fill")

    def test_a_file_a_value_names_is_read_from_the_commands_folder(self):
        write(self.repo, "sub/project.json", '{"base": "project/alpha", "head": "x"}')
        write(self.repo, "sub/loop.json", '{"base": "loop/001-export", "head": "x"}')
        write(self.repo, "sub/ref.txt", "refs/heads/project/alpha")
        write(self.repo, "sub/own.txt", f"refs/heads/{BRANCH}")
        sub = os.path.join(self.repo, "sub")
        self.refused("gh api repos/o/r/merges --input project.json", sub)
        self.passes("gh api repos/o/r/merges --input loop.json", sub)
        self.refused("gh api repos/o/r/git/refs -F ref=@ref.txt -f sha=x", sub)
        self.passes("gh api repos/o/r/git/refs -F ref=@own.txt -f sha=x", sub)
        self.refused("gh api repos/o/r/merges --input loop.json")  # no such file in the repo's top folder: unread
        self.refused("echo '{}' > late.json && gh api repos/o/r/merges --input late.json", sub)


class PassTables(Wired):
    """The ordinary commands of C3b's pass tables, through loop_gate itself: none refused by the project rule."""

    def commands(self):
        git = [f"git {command}" for command in (*ORDINARY_GIT, *ALLOWED_ON_LOOP)]
        git += [f"git -c {shlex.quote(setting)} {command}" for setting, command in ORDINARY_SETTINGS]
        gh = [f"gh {command}" for command in (*ORDINARY_GH, *ALLOWED_GH)]
        return [command.replace("loop/x", BRANCH).replace("loop/001-demo", BRANCH).replace("project/demo",
                                                                                              "project/alpha")
                for command in dict.fromkeys(git + gh)]

    def test_on_a_loop_branch_no_ordinary_command_is_refused_by_the_project_rule(self):
        hits = {command: self.moved(command) for command in self.commands()}
        self.assertEqual({command: found for command, found in hits.items() if found}, {})
        self.assertGreaterEqual(len(hits), 160)

    def test_in_a_lead_session_on_the_default_branch_none_is_refused_by_the_project_rule(self):
        self.git("checkout", "-q", "main")
        hits = {command: self.moved(command) for command in self.commands()}
        self.assertEqual({command: found for command, found in hits.items() if found}, {})

    def test_the_wiring_adds_no_refusal_to_any_ordinary_command(self):
        for place in (BRANCH, "main"):
            self.git("checkout", "-q", place)
            for command in self.commands():
                with mock.patch.object(gate_project_wire, "git_found", return_value=[]), \
                        mock.patch.object(gate_project_wire, "gh_found", return_value=[]):
                    before = [str(item) for item in self.refusals(command)]
                after = [str(item) for item in self.refusals(command)]
                self.assertEqual(after, before, (place, command))


if __name__ == "__main__":
    unittest.main()
