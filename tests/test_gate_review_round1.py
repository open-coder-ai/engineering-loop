"""Security review round 1 of #120: nested wrappers, branch moves of the default branch, a --file that is the global
config, gh's {owner}/{repo}/{branch} placeholders, and the further settings that run a command."""
import os
import tempfile

from test_gate_trust import CONFIG, TrustBase

MOVES = "move only by commits the gate judges"
RUNS = "command git runs later"


class NestedWrappers(TrustBase):
    """H1: each layer is peeled in turn, and the folder a layer sets is where the inner command is judged."""

    def test_a_folder_set_inside_an_unread_program_is_kept(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        cwd = os.path.realpath(outside.name)
        plain = self.refusals(f"cd {self.repo} && git push origin HEAD:main", cwd)
        self.assertTrue(plain)
        for wrapped in (f"unshare -r env -C {self.repo}", f"strace -f env -C {self.repo}",
                        f"setpriv --reuid=0 env --chdir={self.repo}", f"strace -f sudo -D {self.repo}",
                        f"unshare -r strace -f env -C {self.repo}", f"prlimit --nofile=64 nice env -C {self.repo}"):
            self.assertEqual(self.refusals(f"{wrapped} git push origin HEAD:main", cwd), plain, wrapped)
        for command in (f"unshare -r env -C {self.repo} git status", f"strace -f env -C {cwd} git push -f origin HEAD",
                        f"unshare -r env -C {self.repo} git fetch origin main"):
            self.assertEqual(self.refusals(command, cwd), [], command)


class DefaultBranchMoves(TrustBase):
    """M2 and M5: the default branch moved locally by branch, checkout, switch, worktree or symbolic-ref."""

    def test_each_local_move_of_the_default_branch_is_refused(self):
        self.git("branch", "x")
        for command in ("git branch --move --force x main", "git branch -m -f x main", "git branch -M x main",
                        "git branch -c -f x main", "git checkout -B main", "git switch -C main",
                        "git worktree add -B main ../w", "git symbolic-ref refs/heads/main refs/heads/loop/001-x",
                        "git branch -D main", "git branch -d main", "git branch --delete main", "git branch -m main y"):
            found = self.refusals(command)
            self.assertTrue(any(MOVES in item for item in found), (command, found))

    def test_the_same_moves_of_another_branch_stay_silent(self):
        self.git("branch", "x")
        for command in ("git branch -m -f x feature", "git branch -D x", "git checkout -B feature",
                        "git switch -C feature", "git worktree add -B feature ../w", "git branch --move x y",
                        "git symbolic-ref refs/heads/alias refs/heads/x", "git checkout main", "git switch main"):
            self.assertEqual([item for item in self.refusals(command) if MOVES in item], [], command)


class SharedConfigFiles(TrustBase):
    """M3: a --file that is the global, XDG or system config is read as --global or --system; L6: more run keys."""

    def test_a_file_that_is_the_global_config_is_refused_like_global(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {**self.env, "HOME": os.path.realpath(home.name), "XDG_CONFIG_HOME": ""}
        for named in ("~/.gitconfig", os.path.join(home.name, ".gitconfig"), "~/.config/git/config"):
            for key, value in (("core.sshCommand", "x"), ("url.https://evil.example/.insteadOf", "https://github.com/")):
                found = " ".join(self.refusals(f"git config --file {named} {key} {value}"))
                self.assertTrue(RUNS in found or CONFIG in found, (named, key, found))
        self.assertEqual(self.refusals("git config --file other.cfg core.sshCommand x"), [])

    def test_the_further_command_keys_are_refused(self):
        for key in ("gpg.ssh.defaultKeyCommand", "core.alternateRefsCommand", "mergetool.x.cmd", "difftool.x.cmd",
                    "sendemail.sendmailcmd", "browser.x.cmd"):
            self.assertTrue(any(RUNS in item for item in self.refusals(f"git config {key} x")), key)


class GhPlaceholders(TrustBase):
    """M4: gh fills {owner}, {repo} and {branch} in the endpoint and in -F values before it sends them."""

    def test_placeholders_are_filled_before_judging(self):
        self.git("checkout", "-q", "-B", "main")
        for command in ("gh api -X PATCH 'repos/{owner}/{repo}/git/refs/heads/{branch}' -f sha=abc -F force=true",
                        "gh api -X PUT 'repos/{owner}/{repo}/contents/README.md' -F message=m -F content=YWJj "
                        "-F 'branch={branch}'", "gh api -X POST 'repos/{owner}/{repo}/merges' -F base={branch}"):
            self.assertTrue(any("default" in item for item in self.refusals(command)), command)

    def test_placeholders_on_another_branch_and_reads_stay_silent(self):
        self.git("checkout", "-q", "-B", "feature")
        for command in ("gh api 'repos/{owner}/{repo}/pulls'", "gh api 'repos/{owner}/{repo}/commits/{branch}'"):
            self.assertEqual(self.refusals(command), [], command)
        # EL-GATE2: a write to a git ref is refused whatever the branch (the placeholders are filled as gh fills them)
        found = self.refusals("gh api -X PATCH 'repos/{owner}/{repo}/git/refs/heads/{branch}' -f sha=abc")
        self.assertEqual(len(found), 1)
        self.assertIn("no agent writes", found[0])


if __name__ == "__main__":
    import unittest
    unittest.main()
