"""Tests for the gate's refusal of a git push that forces, mirrors, prunes or deletes, and its silence on others."""
import json
import sys
import unittest

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import gate_push  # noqa: E402

FORCE = "an agent never forces a push"
LOOP = "loop/001-export"

ALLOWED = (
    "git push", "git push -u origin loop/001-export", "git push origin HEAD", "git push origin loop/001-export",
    "git push origin HEAD:refs/heads/loop/001-export", "git push origin HEAD:loop/001-export", "git push -u",
    "git push --follow-tags", "git push --follow-tags origin HEAD", "git push --tags", "git push origin --tags",
    "git push --dry-run", "git push -n origin HEAD", "git push -q", "git push --quiet origin HEAD", "git push -v",
    "git push --verbose origin HEAD", "git push --set-upstream origin HEAD", "git push --atomic origin HEAD",
    "git push --thin --progress origin HEAD", "git push --signed=if-asked origin HEAD",
    "git push --recurse-submodules=check origin HEAD", "git push -o ci.skip origin HEAD",
    "git push -o -f origin HEAD", "git push --push-option=ci.skip origin HEAD", "git push --push-option -f origin HEAD",
    "git push --no-force-with-lease origin HEAD", 'git push origin "loop/001-export"', 'git push origin "feature+x"',
    "git push origin feature+x", "git push origin a+b:feature+x", "git push -- origin HEAD",
    "git commit -m 'do not --force'", 'git commit -m "never git push -f"', "git commit -m 'bump +main'",
    "git commit -m 'git push --delete origin x' --allow-empty", 'echo "git push -f" > notes.md',
    "echo '+main' > notes.md", "echo 'git push origin :feature' >> notes.md", "grep -rn -- '--force' docs",
    "git log --grep='--force' --oneline", "git status", "git add . && git push", "git add -A; git push origin HEAD",
    "(git push origin HEAD)", "{ git push origin HEAD; }", "GIT_TERMINAL_PROMPT=0 git push",
    "git -C . push origin HEAD",
    "git -c push.default=current push", "git -c push.default=simple push", "git -c push.followTags=true push",
    "git -c remote.origin.push=HEAD:loop/001-export push", "git config push.default", "git status | git push",
)
ON_PROJECT = (
    "git push", "git push -u origin project/demo", "git push origin HEAD", "git push origin project/demo",
    "git push origin HEAD:project/demo", "git push origin HEAD:refs/heads/project/demo", "git push --follow-tags",
    "git push --dry-run", "git push -q", "git push --tags", 'git push origin "project/demo+x"',
)
REFUSED = (
    "git push -f", "git push --force", "git push -f origin HEAD", "git push origin HEAD -f", "git push origin --force",
    "git push -fu origin loop/001-export", "git push -uf origin loop/001-export", "git push -vf origin HEAD",
    "git push -n -f", "git push -ou -f origin HEAD", "git push --force-with-lease",
    "git push --force-with-lease=loop/001-export origin HEAD",
    "git push origin HEAD --force-with-lease=loop/001-export:abc",
    "git push --force-if-includes --force-with-lease origin HEAD", "git push --force-if-includes origin HEAD",
    "git push origin +HEAD:loop/001-export", "git push origin +HEAD:refs/heads/loop/001-export",
    "git push origin +refs/heads/loop/001-export", "git push origin +loop/001-export", "git push origin +HEAD",
    "git push origin +feature", "git push origin +refs/heads/x", "git push origin +refs/tags/v1",
    "git push origin +:feature",
    "git push -- origin +HEAD:loop/001-export", "git push --repo origin +HEAD:loop/001-export", "git push --mirror",
    "git push --mirror origin", "git push --prune origin", "git push --prune origin 'refs/heads/*:refs/heads/*'",
    "git push --delete origin feature", "git push -d origin feature", "git push origin --delete feature",
    "git push origin :feature", "git push origin :refs/heads/feature", "git push origin :refs/tags/v1",
    "git push -fd origin loop/001-export", "git push origin :loop/001-export",
)
QUOTED = (
    'git push "--force"', "git push '--force' origin HEAD", 'git push --for""ce', 'git push -"f"', "git push --f\\orce",
    'git push origin "+HEAD:loop/001-export"', "git push origin '+'\"HEAD\"",
    'git push "--force-with-lease" origin HEAD',
    "git push --forc origin HEAD", "git push --force-with origin HEAD", "git push --del origin feature",
    "git push --mir", "git push --prun origin", 'git push origin ":feature"', "git push origin ':refs/heads/feature'",
    "git push '-f'", "git push \"-fu\" origin HEAD", "git push origin --for''ce",
)
WRAPPED = (
    "git -C {repo} push -f", "git -C {repo} push origin +HEAD:loop/001-export", "git -C {repo} push --delete origin x",
    "GIT_TERMINAL_PROMPT=0 git push -f", "env GIT_TERMINAL_PROMPT=0 git push -f", "command git push -f",
    "git add . && git push -f", "git status; git push --force", "true || git push -f origin HEAD",
    "git fetch && git push --force-with-lease origin HEAD", "(git push -f origin HEAD)", "{ git push -f origin HEAD; }",
    "git status | git push -f", "echo $(git push -f origin HEAD)", "echo `git push -f origin HEAD`",
    "sh -c 'git push -f origin HEAD'", 'bash -c "git push --force"', 'eval "git push -f"', "git-push -f",
    "git send-pack --force origin HEAD", "F=-f; git push $F origin HEAD", "cd {repo} && git push -f",
    "git -c alias.p='push -f' p", "git -c alias.p='push --force-with-lease' p origin HEAD",
    "git -c remote.origin.push=+HEAD:loop/001-export push", "git -c remote.origin.push=+refs/heads/*:refs/heads/* push",
    "git -c remote.origin.mirror=true push", "git -c remote.origin.push=:feature push",
)


class Force(base.Blind):
    """A git push that forces, mirrors, prunes or deletes is refused in a repo the loop knows; other pushes are not."""

    def reason(self, command, **where):
        """Return the hook's refusal for a command, or an empty string."""
        return self.hook(command.replace("{repo}", self.repo), **where) or ""

    def test_the_pushes_that_force_or_delete_are_refused_and_silent_in_a_repo_the_loop_does_not_know(self):
        for command in REFUSED + QUOTED + WRAPPED:
            self.assertIn(FORCE, self.reason(command), command)
            quiet = self.hook(command.replace("{repo}", self.plain), cwd=self.plain, env=self.unknown())
            self.assertIsNone(quiet, command)

    def test_the_same_pushes_are_refused_on_the_project_branch_and_on_the_default_branch(self):
        for place in (["-b", "project/demo", "main"], ["main"]):
            self.git("checkout", "-q", *place)
            for command in REFUSED + QUOTED:
                self.assertIn(FORCE, self.reason(command), (place, command))

    def test_pushes_that_force_nothing_pass_on_a_loop_branch(self):
        self.assertGreaterEqual(len(ALLOWED), 25)
        for command in ALLOWED:
            self.assertIsNone(self.hook(command), command)

    def test_pushes_that_force_nothing_pass_on_the_project_branch(self):
        self.git("checkout", "-q", "-b", "project/demo", "main")
        for command in ON_PROJECT:
            self.assertIsNone(self.hook(command), command)

    def test_a_push_that_skips_hooks_keeps_its_own_refusal(self):
        said = self.reason("git push --no-verify")
        self.assertIn("skips git hooks", said)
        self.assertNotIn(FORCE, said)

    def test_the_refusal_names_the_form_and_what_to_do_instead(self):
        for command, form in (("git push -f", "with --force"), ("git push origin +HEAD:x", "forcing refspec +HEAD:x"),
                              ("git push -d origin x", "with --delete"), ("git push origin :x", "deleting refspec :x"),
                              ("git push --force-with-lease=x", "with --force-with-lease"),
                              ("git push --prune", "--prune")):
            said = self.reason(command)
            self.assertIn(form, said, command)
            self.assertIn("Make a new commit instead; an item branch is never rewritten.", said, command)

    def test_a_force_in_the_repos_own_config_is_seen_by_a_push_that_names_no_refspec(self):
        self.git("config", "alias.pf", "push --force")
        self.assertIn(FORCE, self.reason("git pf"))
        self.git("config", "remote.origin.push", "+HEAD:loop/001-export")
        self.assertIn("remote.<name>.push", self.reason("git push"))
        self.assertNotIn(FORCE, self.reason("git push origin HEAD"))
        self.git("config", "--unset", "remote.origin.push")
        self.git("config", "remote.origin.mirror", "true")
        self.assertIn("remote.<name>.mirror", self.reason("git push"))

    def test_an_option_built_at_run_time_is_unreadable_on_a_loop_branch_and_a_plain_word_is_not(self):
        for command in ("git push origin -$X", "git push origin HEAD --for$(echo ce)", "git push origin +$B:x",
                        "git push origin :$B"):
            self.assertIn("a push names an option or refspec", self.reason(command), command)
            self.git("checkout", "-q", "main")
            self.assertNotIn("a push names an option or refspec", self.reason(command), command)
            self.git("checkout", "-q", LOOP)
        self.assertIsNone(self.hook("git push origin $BRANCH"))

    def test_a_force_in_what_the_gate_cannot_read_follows_its_stance_for_a_loop_branch(self):
        for command in ('eval "$CMD"', "sh <<'END'\ngit push -f\nEND", "printf 'git push -f' | sh", "bash -c \"$X\""):
            self.assertIn(base.UNREADABLE, self.reason(command), command)
        self.git("checkout", "-q", "main")
        self.assertIsNone(self.hook("sh <<'END'\ngit push -f\nEND"))

    def test_a_powershell_call_is_refused_unread_where_the_loop_judges(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "tool_input": {"command": "git push -f"}}
        stdin = json.dumps({**payload, "cwd": self.repo})
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=stdin)
        self.assertEqual(code, 0, err)
        self.assertIn("not PowerShell", json.loads(out)["permissionDecisionReason"])
        code, out, err = run_script("loop_gate.py", "hook", env=self.unknown(),
                                    stdin=json.dumps({**payload, "cwd": self.plain}))
        self.assertEqual((code, out.strip()), (0, ""), err)

    def test_the_forms_are_read_from_the_arguments_alone(self):
        self.assertEqual(gate_push.forms(["-fu", "origin", "HEAD"]), ["--force"])
        self.assertEqual(gate_push.forms(["origin", "HEAD:x", "+a:b"]), ["the forcing refspec +a:b"])
        self.assertEqual(gate_push.forms(["-o", "-f", "origin", "HEAD"]), [])
        self.assertEqual(gate_push.forms(["origin"], [":x", "+y"]), [
            "the deleting refspec :x (remote.<name>.push)", "the forcing refspec +y (remote.<name>.push)"])
        self.assertEqual(gate_push.forms(["origin"], ["--mirror"]), ["--mirror (remote.<name>.mirror)"])

    def test_a_valueless_boolean_key_reads_as_true(self):
        for place in ([], ["-b", "project/demo", "main"]):
            if place:
                self.git("checkout", "-q", *place)
            self.assertIn("mirror", self.reason("git -c remote.origin.mirror push"), place)
            self.assertIn("mirror", self.reason("git -c remote.origin.mirror=yes push"), place)
            self.assertNotIn("mirror", self.reason("git -c remote.origin.mirror=false push"), place)

    def test_a_variable_in_the_value_of_an_option_forces_nothing_and_passes(self):
        for command in ("git push --push-option=$X origin HEAD", "git push --signed=$S origin HEAD",
                        "git push --recurse-submodules=$M origin HEAD", "git push -o$X origin HEAD",
                        "git push -o $X origin HEAD", "git push --push-option $X origin HEAD",
                        "git push -uo$X origin HEAD"):
            self.assertIsNone(self.hook(command), command)
        for command in ("git push -$X origin HEAD", "git push --$X=y origin HEAD", "git push origin -$X"):
            self.assertIn("a push names an option or refspec", self.reason(command), command)

    def test_a_default_value_that_is_a_force_is_refused(self):
        for command in ("git push ${F:--f} origin HEAD", "git push origin HEAD ${F-+HEAD:x}", "git push ${F:=--force}",
                        "git push origin ${S:-+HEAD:x}", "git push origin ${S:+:feature}", "git push ${F:--delete} x"):
            self.assertIn(FORCE, self.reason(command), command)
        for command in ("git push origin ${B:-HEAD}", "git push ${R:-origin} HEAD",
                        "git push -u origin ${B:-loop/001-export}"):
            self.assertNotIn(FORCE, self.reason(command), command)

    def test_a_wrapper_before_git_is_read(self):
        for command in ("builtin command git push -f", "exec -a x git push -f", "exec git push --force",
                        "command builtin exec git push -d origin x"):
            self.assertIn(FORCE, self.reason(command), command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)


if __name__ == "__main__":
    unittest.main()
