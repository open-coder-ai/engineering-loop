"""P5b round 6 (B2): a session never writes the person's own git config, by the file tools or by the shell.

~/.gitconfig, ~/.config/git/** and $XDG_CONFIG_HOME/git/** decide what git runs (a filter, an alias, a credential
helper, a hook path) in every repository. Reading them stays allowed.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
from test_gate_layout2 import Layout2Base  # noqa: E402

ACCOUNT = "account git config"
WRITES = ("echo x >> ~/.gitconfig", "cp a ~/.gitconfig", "printf x > $HOME/.gitconfig", "echo x > ${HOME}/.gitconfig",
          "tee ~/.config/git/config", "tee -a ~/.config/git/ignore", "sed -i s/a/b/ ~/.gitconfig",
          "mv a ~/.config/git/ignore", "install a ~/.gitconfig", "ln -s a ~/.gitconfig", "rm ~/.gitconfig",
          "{ echo x; } >> ~/.gitconfig", "cd ~ && echo x >> .gitconfig", "cd ~/.config/git && echo x > config",
          "cp a ~/.*itconfig", "git config --global user.name x", "git config --global --unset user.name",
          "git config --global --edit", "git -C . config --global alias.st '!sh'",
          "git config --file ~/.gitconfig filter.x.clean prog", "git config set --global core.pager prog",
          "git config --global --add include.path /x", "sh -c 'echo x >> ~/.gitconfig'",
          "echo x | tee ~/.config/git/config")
READS = ("cat ~/.gitconfig", "ls ~/.config/git", "git config --global --list", "git config --global user.name",
         "git config --get user.name", "git config user.name x", "grep alias ~/.gitconfig", "echo hi")


class AccountConfig(Layout2Base):
    """The gate with HOME at a made-up account home that holds a .gitconfig and a .config/git folder."""

    def setUp(self):
        """Make the account's home and name it, and an XDG folder, in the environment."""
        super().setUp()
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.account = os.path.realpath(base.name)
        write(self.account, ".gitconfig", "[user]\n\tname = A\n")
        write(os.path.join(self.account, ".config", "git"), "config", "[user]\n\temail = a@example.com\n")
        write(os.path.join(self.account, ".config", "git"), "ignore", "x\n")
        self.xdg = os.path.join(self.account, "xdg")
        write(os.path.join(self.xdg, "git"), "config", "x\n")
        self.env.update({"HOME": self.account})

    def test_the_shell_writes_to_the_account_config_are_refused(self):
        for command in WRITES:
            for cwd in (self.repo, self.mine):
                with self.subTest(command=command, cwd=os.path.basename(cwd)):
                    found = self.refusals(command, cwd, session=cwd if cwd == self.mine else None)
                    self.assertTrue(any(ACCOUNT in str(item) for item in found), f"allowed: {command}")

    def test_the_xdg_config_home_git_folder_is_guarded_too(self):
        env = {"XDG_CONFIG_HOME": self.xdg}
        for command in (f"echo x >> {self.xdg}/git/config", "echo x >> $XDG_CONFIG_HOME/git/config",
                        "tee $XDG_CONFIG_HOME/git/ignore", f"cp a {self.xdg}/git/config"):
            with self.subTest(command=command):
                found = self.refusals(command, self.repo, env=env)
                self.assertTrue(any(ACCOUNT in str(item) for item in found), command)

    def test_the_file_tools_may_not_write_the_account_config(self):
        for tool in ("Write", "Edit"):
            for path in (os.path.join(self.account, ".gitconfig"), os.path.join(self.account, ".config/git/config"),
                         os.path.join(self.account, ".config/git/attributes")):
                with self.subTest(tool=tool, path=path[len(self.account):]):
                    self.assertIn(ACCOUNT, self.file_tool(tool, path))

    def test_reading_and_the_ordinary_commands_stay_allowed(self):
        for command in READS:
            with self.subTest(command=command):
                self.assertFalse(any(ACCOUNT in str(item) for item in self.refusals(command, self.repo)), command)
        self.assertEqual(self.file_tool("Write", os.path.join(self.account, "notes.txt")), "")
        self.assertEqual(self.file_tool("Write", os.path.join(self.account, ".config", "other", "x")), "")


if __name__ == "__main__":
    unittest.main()
