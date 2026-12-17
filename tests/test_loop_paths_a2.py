"""A specs repo keeps what plain git keeps (review C-L 4, 5 and 8): a renamed branch keeps its upstream, a config write
by another process while a command runs does not lock the repo out, and reflogs, FETCH_HEAD and ORIG_HEAD survive."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_verify_checkouts_p5c import Base

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=T", "-c", "user.email=t@e.x"]


class Specs(Base):
    """The specs repo of the Base case, run through the loop's own git and through plain git."""

    def plain(self, *args, folder=None):
        """Run an unhardened git in the specs repo (setup and the checks); return its stdout."""
        return subprocess.run([*GIT, "-C", folder or self.specs, *args], capture_output=True, text=True,
                              check=True).stdout

    def loop(self, *args):
        """Run git through the loop's runner in the specs repo; return the finished process."""
        return loop_paths.run_in(self.specs, list(args), capture_output=True, text=True, check=False)

    def config(self, key):
        """Return the value of a key in the specs repo's own config, or None."""
        done = subprocess.run([*GIT, "-C", self.specs, "config", "--get-all", key], capture_output=True, text=True,
                              check=False)
        return done.stdout.strip() or None

    def branch_with_upstream(self, name="feat"):
        """Make a branch with an upstream (a second clone is the remote)."""
        remote = os.path.join(self.scratch, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        loop_paths.trust_local(remote)
        self.plain("remote", "add", "up", remote)
        self.plain("checkout", "-q", "-b", name)
        write(self.specs, "feat.txt", "x\n")
        self.plain("add", "-A")
        self.plain("commit", "-q", "-m", "feat")
        self.plain("push", "-q", "-u", "up", name)


class RenameKeepsUpstream(Specs):
    """Item 4: `git branch -m` carries the branch's settings to the new name."""

    def test_branch_m_moves_the_upstream_to_the_new_name(self):
        self.branch_with_upstream()
        done = self.loop("branch", "-m", "feat", "feat2")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.config("branch.feat2.remote"), "up")
        self.assertEqual(self.config("branch.feat2.merge"), "refs/heads/feat")
        self.assertIsNone(self.config("branch.feat.remote"))

    def test_the_upstream_can_be_unset_through_the_loop(self):
        self.branch_with_upstream()
        done = self.loop("branch", "--unset-upstream", "feat")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(self.config("branch.feat.remote"))

    def test_a_branch_listing_and_a_plain_branch_create_still_work(self):
        self.branch_with_upstream()
        self.assertIn("feat", self.loop("branch", "--list").stdout)
        self.assertEqual(self.loop("branch", "copy").returncode, 0)
        self.assertEqual(self.config("branch.feat.remote"), "up")


class ConcurrentConfigWrite(Specs):
    """Item 5: another process writes an allowed config key while a read-only command runs."""

    def run_with_write(self, key, value, *args, word="status"):
        """Run a loop command; between the snapshot and the sync-back another process sets `key`."""
        real, written = subprocess.run, []

        def interfere(argv, *rest, **options):
            """Write the key with plain git just before the command's git process starts (once)."""
            if isinstance(argv, list) and word in argv and argv[0] == "git" and not written:
                written.append(True)
                self.plain("config", key, value)
            return real(argv, *rest, **options)
        with mock.patch.object(loop_paths.subprocess, "run", interfere):
            return self.loop(*args)

    def test_an_allowed_key_written_beside_a_read_only_command_does_not_lock_the_repo_out(self):
        done = self.run_with_write("branch.main.description", "notes", "status", "--short")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.loop("status", "--short").returncode, 0)
        self.assertEqual(self.config("branch.main.description"), "notes")

    def test_a_key_outside_the_allow_list_written_beside_a_command_still_locks_the_repo(self):
        with self.assertRaises(loop_paths.NotSet):
            self.run_with_write("core.fsmonitor", "touch /nope", "status", "--short")
        with self.assertRaises(loop_paths.NotSet):
            self.loop("status", "--short")

    def test_a_write_beside_a_command_that_writes_the_config_too_is_refused_never_lost(self):
        """The command's whole private file would replace the other process's key: refuse, and keep both as they were."""
        self.branch_with_upstream()
        for word, args in (("branch", ("branch", "-m", "feat", "feat2")),
                           ("config", ("config", "branch.feat.description", "mine")),
                           ("remote", ("remote", "set-url", "up", self.specs))):
            with self.subTest(word):
                with self.assertRaises(loop_paths.NotSet) as caught:
                    self.run_with_write("branch.main.description", f"notes-{word}", *args, word=word)
                self.assertIn("run it again", str(caught.exception))
                self.assertEqual(self.config("branch.main.description"), f"notes-{word}")
                self.assertEqual(self.config("branch.feat.remote"), "up")
                self.assertIsNone(self.config("branch.feat2.remote"))

    def test_a_write_beside_a_branch_listing_is_kept(self):
        self.branch_with_upstream()
        done = self.run_with_write("branch.main.description", "kept", "branch", "--list", word="branch")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.config("branch.main.description"), "kept")
        self.assertEqual(self.config("branch.feat.remote"), "up")

    def test_a_command_with_no_concurrent_write_is_unchanged(self):
        self.assertEqual(self.loop("status", "--short").returncode, 0)


class Reflogs(Specs):
    """Item 8: what git keeps beside the refs."""

    def test_the_reflog_of_head_reaches_back_through_the_loop(self):
        write(self.specs, "a.txt", "a\n")
        self.plain("add", "-A")
        self.plain("commit", "-q", "-m", "one")
        write(self.specs, "a.txt", "b\n")
        self.plain("commit", "-q", "-am", "two")
        done = self.loop("rev-parse", "HEAD@{1}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), self.plain("rev-parse", "HEAD~1").strip())

    def test_a_commit_the_loop_makes_is_in_the_reflog_plain_git_reads(self):
        write(self.specs, "a.txt", "a\n")
        self.assertEqual(self.loop("add", "-A").returncode, 0)
        self.assertEqual(self.loop("commit", "-q", "-m", "viaLoop").returncode, 0)
        self.assertIn("viaLoop", self.plain("reflog", "-n", "1"))

    def test_fetch_head_and_orig_head_are_kept(self):
        self.branch_with_upstream()
        self.assertEqual(self.loop("fetch", "up").returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.specs, ".git", "FETCH_HEAD")))
        self.assertEqual(self.loop("reset", "-q", "--hard", "HEAD~1").returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.specs, ".git", "ORIG_HEAD")))
        again = self.loop("reset", "-q", "--hard", "ORIG_HEAD")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.loop("merge", "FETCH_HEAD").returncode, 0)

    def test_a_repo_with_no_reflog_still_works(self):
        shutil_rm = os.path.join(self.specs, ".git", "logs")
        subprocess.run(["rm", "-r", shutil_rm], check=True)
        self.assertEqual(self.loop("status", "--short").returncode, 0)


if __name__ == "__main__":
    unittest.main()
