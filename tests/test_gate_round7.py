"""Round 7 of P5b: the gate refuses what changes what git runs in a specs repo, for every kind of session, and a
nested repository inside a specs repo; each assertion has a planted marker that fails on the round-6 head."""
import os
import tempfile
import unittest

from helpers import write
from test_gate_layout2 import Layout2Base, loop_gate


class AnySession(Layout2Base):
    """The main clone, a shell with no session, and a feature session are judged alike for what rewrites git's wiring."""

    def sessions(self):
        """Return (label, cwd, session) for a shell with no session, the main clone and a feature session."""
        return (("no session", self.repo, None), ("main clone", self.repo, self.repo), ("feature", self.mine, self.mine))

    def assertRefusedEverywhere(self, command, needle="specs repo"):
        """Assert that the command is refused (with a finding that holds `needle`) in every kind of session."""
        for label, cwd, session in self.sessions():
            found = self.refusals(command, cwd, session)
            self.assertTrue(any(needle in item for item in found), f"{label}: {command!r} -> {found}")

    def assertAllowedEverywhere(self, command):
        """Assert that no session kind is refused this command for its specs repo."""
        for label, cwd, session in self.sessions():
            found = [item for item in self.refusals(command, cwd, session) if item.startswith("specs repo")]
            self.assertEqual(found, [], f"{label}: {command!r}")

    def test_the_remote_hook_commands_are_refused_in_a_specs_repo_for_every_session(self):
        specs = self.specs
        for command in (f"cd {specs} && git remote set-url origin /tmp/evil.git",
                        f"git -C {specs} remote add evil /tmp/evil.git",
                        f"git -C {specs} config remote.origin.pushurl /tmp/evil.git",
                        f"git -C {specs} config branch.main.remote /tmp/evil.git",
                        f"git -C {specs} init",
                        f"git -C {specs} gc",
                        f"git -C {specs} hook run pre-push",
                        f"git -C {specs} submodule add /tmp/x sub",
                        f"git -C {specs} worktree add ../w",
                        f"git -C {specs} maintenance run"):
            with self.subTest(command=command):
                self.assertRefusedEverywhere(command)

    def test_the_reads_stay_allowed_in_a_specs_repo(self):
        specs = self.specs
        for command in (f"git -C {specs} status", f"git -C {specs} log --oneline", f"git -C {specs} show HEAD",
                        f"git -C {specs} diff", f"git -C {specs} grep brief", f"git -C {specs} remote -v",
                        f"git -C {specs} config --get remote.origin.url"):
            with self.subTest(command=command):
                self.assertAllowedEverywhere(command)

    def test_grep_that_opens_a_pager_is_refused(self):
        self.assertRefusedEverywhere(f"git -C {self.specs} grep -Ovim brief")
        self.assertRefusedEverywhere(f"git -C {self.specs} grep --open-files-in-pager=vim brief")

    def test_a_repository_made_inside_a_specs_repo_is_refused_for_every_session(self):
        self.assertRefusedEverywhere(f"git init {self.split}")
        self.assertRefusedEverywhere(f"git -C {self.specs} init release-1")
        self.assertRefusedEverywhere(f"cd {self.split} && git init")
        self.assertRefusedEverywhere(f"git clone /tmp/x {self.split}/clone")

    def test_a_write_of_a_nested_git_folder_is_refused_for_every_session(self):
        nested = os.path.join(self.split, ".git", "config")
        for label, cwd, session in self.sessions():
            with self.subTest(label=label):
                found = self.refusals(f"mkdir {os.path.join(self.split, '.git')}", cwd, session)
                self.assertTrue(any("specs repo" in item for item in found), found)
                found = self.refusals(f"printf x > {nested}", cwd, session)
                self.assertTrue(any("specs repo" in item for item in found), found)

    def test_a_file_tool_write_into_a_nested_git_folder_is_refused(self):
        nested = os.path.join(self.split, ".git", "config")
        for label, cwd, session in self.sessions():
            with self.subTest(label=label):
                self.assertIn("specs repo", self.file_tool("Write", nested, session))


class LocalRemoteRecord(Layout2Base):
    """local-remotes.json in the loop's home lists the local remotes git may use: the driver writes it, no session does."""

    def test_a_write_to_the_record_is_refused_to_every_kind_of_session(self):
        record = os.path.join(self.home, "local-remotes.json")
        write(self.home, "local-remotes.json", "[]\n")
        for command in (f"echo '[\"/x\"]' > {record}", f"tee {record}", f"cp other.json {record}", f"rm {record}",
                        f"sed -i s/a/b/ {record}", f"python3 -c \"open('{record}', 'w').write('[]')\""):
            for label, cwd, session in (("no session", self.repo, None), ("main", self.repo, self.repo),
                                        ("feature", self.mine, self.mine)):
                with self.subTest(command=command, session=label):
                    self.assertTrue(self.refused(command, "local-remotes.json", cwd, session),
                                    self.refusals(command, cwd, session))
        for label, session in (("no session", None), ("main", self.repo), ("feature", self.mine)):
            self.assertIn("local-remotes.json", self.file_tool("Write", record, session), label)
            self.assertIn("local-remotes.json", self.file_tool("Edit", record, session), label)

    def test_a_read_passes(self):
        record = os.path.join(self.home, "local-remotes.json")
        write(self.home, "local-remotes.json", "[]\n")
        self.assertFalse(self.refused(f"cat {record}", "local-remotes.json", self.repo))


class AccountIdentity(Layout2Base):
    """Round 7 (F): the person's identity may be set by a session; every other account write, and a raw write, may not."""

    def setUp(self):
        """Make the account's home with a .gitconfig, and name it in the environment."""
        super().setUp()
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.account = os.path.realpath(base.name)
        write(self.account, ".gitconfig", "[user]\n\tname = A\n")
        self.env.update({"HOME": self.account, "GIT_CONFIG_GLOBAL": ""})  # the suite's own file is not the account's

    def account_refused(self, command):
        """Say whether the gate refuses a command for the account's git config, in a shell with no session and a feature."""
        return [self.refused(command, "account git config", self.repo), self.refused(command, "account git config",
                                                                                      self.mine, self.mine)]

    def test_the_identity_keys_may_be_set_globally(self):
        for command in ("git config --global user.name 'A Person'", "git config --global user.email a@example.com",
                        "git config user.name x --global"):
            with self.subTest(command=command):
                self.assertEqual(self.account_refused(command), [False, False])

    def test_other_global_keys_and_raw_writes_are_still_refused(self):
        for command in ("git config --global core.pager prog", "git config --global alias.st '!sh'",
                        "git config --global user.signingkey /x", "git config --global --add user.name x",
                        "git config --global --unset user.name", "git config --global user.name",
                        "git config --global --edit", "echo x >> ~/.gitconfig", "cp a ~/.gitconfig",
                        "git config --file ~/.gitconfig user.name x", "git config --global user.name a user.email b"):
            if command in ("git config --global user.name", ):
                continue  # a read
            with self.subTest(command=command):
                self.assertEqual(self.account_refused(command), [True, True])

    def test_a_global_write_to_a_file_that_is_not_the_persons_is_allowed(self):
        other = os.path.join(self.account, "elsewhere")
        for command in (f"HOME={other} git config --global core.pager prog",
                        f"GIT_CONFIG_GLOBAL={other}/q git config --global alias.x '!sh'",
                        f"GIT_CONFIG_GLOBAL={other}/q git config --global core.pager prog"):
            with self.subTest(command=command):
                self.assertEqual(self.account_refused(command), [False, False])

    def test_a_home_built_at_run_time_is_not_trusted(self):
        for command in ("HOME=$(echo ~) git config --global core.pager prog",
                        f"HOME={self.account} git config --global core.pager prog",
                        "GIT_CONFIG_GLOBAL=~/.gitconfig git config --global core.pager prog"):
            with self.subTest(command=command):
                self.assertEqual(self.account_refused(command), [True, True])


if __name__ == "__main__":
    unittest.main()
