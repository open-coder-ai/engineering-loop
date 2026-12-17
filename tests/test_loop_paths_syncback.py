"""A command the loop runs on a private git folder and cannot apply is rolled back with no state lost (review C-L 1, 2).

The cases: a commit refused at sync-back must leave the newly staged file on disk, with HEAD, the index and the work
tree as they were; a deadline that runs out during sync-back rolls back too, and the error names the real limit.
"""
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


class SyncBack(Base):
    """A verify checkout the loop runs git on, and helpers that read it with plain git."""

    def plain(self, folder, *args, check=True):
        """Run an unhardened git in a folder (setup and the checks)."""
        return subprocess.run([*GIT, "-C", folder, *args], capture_output=True, text=True, check=check)

    def state(self, folder):
        """Return (HEAD commit, porcelain status, the index's listing) as plain git reports them."""
        return (self.plain(folder, "rev-parse", "HEAD").stdout, self.plain(folder, "status", "--porcelain").stdout,
                self.plain(folder, "ls-files", "-s").stdout)

    def on_main(self):
        """Return a verify checkout switched from its detached HEAD to a branch `work`."""
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "work")
        return checkout

    def refuse_refs(self):
        """Make the sync-back fail when it writes a ref, as a full disk or a read-only ref folder would."""
        real = loop_paths.write_below

        def write_below(descriptor, rel, data, shown):
            """Raise on a ref; write every other file."""
            if rel.startswith("refs/"):
                raise PermissionError(13, "Permission denied", rel)
            return real(descriptor, rel, data, shown)
        return mock.patch.object(loop_paths, "write_below", write_below)

    def test_a_commit_refused_at_sync_back_keeps_the_newly_staged_file_on_disk(self):
        checkout = self.on_main()
        write(checkout, "b.txt", "new\n")
        self.plain(checkout, "add", "b.txt")
        before = self.state(checkout)
        with self.refuse_refs(), self.assertRaises(OSError):
            loop_paths.run_in(checkout, ["commit", "-qm", "b"], capture_output=True, text=True, check=False)
        self.assertTrue(os.path.exists(os.path.join(checkout, "b.txt")))
        self.assertEqual(self.state(checkout), before)
        self.assertIn("A  b.txt", before[1])

    def test_a_refused_commit_keeps_a_staged_change_to_a_tracked_file_and_a_staged_removal(self):
        checkout = self.on_main()
        write(checkout, "c.txt", "c\n")
        self.plain(checkout, "add", "c.txt")
        self.plain(checkout, "commit", "-qm", "c")
        write(checkout, "README.md", "staged edit\n")
        self.plain(checkout, "add", "README.md")
        self.plain(checkout, "rm", "-q", "c.txt")
        before = self.state(checkout)
        with self.refuse_refs(), self.assertRaises(OSError):
            loop_paths.run_in(checkout, ["commit", "-qm", "two"], capture_output=True, text=True, check=False)
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "staged edit\n")
        self.assertFalse(os.path.exists(os.path.join(checkout, "c.txt")))
        self.assertEqual(self.state(checkout), before)

    def test_a_refused_commit_leaves_an_unstaged_edit_of_the_staged_file_alone(self):
        checkout = self.on_main()
        write(checkout, "b.txt", "staged\n")
        self.plain(checkout, "add", "b.txt")
        write(checkout, "b.txt", "staged\nand more\n")
        before = self.state(checkout)
        with self.refuse_refs(), self.assertRaises(OSError):
            loop_paths.run_in(checkout, ["commit", "-qm", "b"], capture_output=True, text=True, check=False)
        with open(os.path.join(checkout, "b.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "staged\nand more\n")
        self.assertEqual(self.state(checkout), before)

    def test_a_commit_that_goes_through_still_commits_the_staged_file(self):
        checkout = self.on_main()
        write(checkout, "b.txt", "new\n")
        self.plain(checkout, "add", "b.txt")
        done = loop_paths.run_in(checkout, ["commit", "-qm", "b"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.plain(checkout, "status", "--porcelain").stdout, "")
        self.assertIn("b.txt", self.plain(checkout, "ls-tree", "-r", "--name-only", "HEAD").stdout)

    def other_branch(self):
        """Return a checkout on main with a branch `other` that holds another README.md."""
        checkout = self.on_main()
        self.plain(checkout, "checkout", "-q", "-b", "other")
        write(checkout, "README.md", "on other\n")
        self.plain(checkout, "commit", "-qam", "other")
        self.plain(checkout, "checkout", "-q", "-")
        return checkout

    def test_a_deadline_that_runs_out_in_sync_back_rolls_back_and_names_the_real_limit(self):
        checkout = self.other_branch()
        before = self.state(checkout)
        with mock.patch.object(loop_paths.Snapshot, "changes", side_effect=subprocess.TimeoutExpired("git", 0)):
            with self.assertRaises(subprocess.TimeoutExpired) as raised:
                loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False,
                                  timeout=37)
        self.assertAlmostEqual(raised.exception.timeout, 37, places=2)
        self.assertIn("37", str(raised.exception))
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "start\n")
        self.assertEqual(self.state(checkout), before)

    def test_a_deadline_that_runs_out_after_some_files_were_applied_puts_them_back(self):
        checkout = self.other_branch()
        before = self.state(checkout)
        head = self.plain(checkout, "symbolic-ref", "HEAD").stdout
        real = loop_paths.Snapshot.sync
        applied = []

        def sync(snapshot, rel, new, descriptor, apply=True):
            """Write the first changed file for real, then run the clock out."""
            if apply and applied:
                raise subprocess.TimeoutExpired("git", 0)
            real(snapshot, rel, new, descriptor, apply)
            if apply:
                applied.append(rel)
        with mock.patch.object(loop_paths.Snapshot, "sync", sync):
            with self.assertRaises(subprocess.TimeoutExpired):
                loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False,
                                  timeout=60)
        self.assertTrue(applied)
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "start\n")
        self.assertEqual(self.plain(checkout, "symbolic-ref", "HEAD").stdout, head)
        self.assertEqual(self.state(checkout), before)

    def test_a_checkout_that_goes_through_still_switches_the_branch_and_the_file(self):
        checkout = self.other_branch()
        done = loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False,
                                 timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "on other\n")
        self.assertEqual(self.plain(checkout, "branch", "--show-current").stdout.strip(), "other")


    def staged_beside_a_branch(self):
        """Return a checkout on `work` with b.txt staged and a branch `other` that commits the same b.txt (the staged
        file is one git takes for unchanged against the commit a checkout makes, so a reset to `work` removes it)."""
        checkout = self.on_main()
        self.plain(checkout, "checkout", "-q", "-b", "other")
        write(checkout, "b.txt", "new\n")
        self.plain(checkout, "add", "b.txt")
        self.plain(checkout, "commit", "-qm", "b on other")
        self.plain(checkout, "checkout", "-q", "work")
        write(checkout, "b.txt", "new\n")
        self.plain(checkout, "add", "b.txt")
        return checkout

    def refuse_head(self):
        """Make the sync-back fail when it writes HEAD, which is what a checkout of a branch changes."""
        real = loop_paths.write_below

        def write_below(descriptor, rel, data, shown):
            """Raise on HEAD; write every other file."""
            if rel == "HEAD":
                raise PermissionError(13, "Permission denied", rel)
            return real(descriptor, rel, data, shown)
        return mock.patch.object(loop_paths, "write_below", write_below)

    def test_a_checkout_refused_at_sync_back_keeps_the_staged_file_the_target_branch_also_holds(self):
        checkout = self.staged_beside_a_branch()
        before = self.state(checkout)
        self.assertIn("A  b.txt", before[1])
        with self.refuse_head(), self.assertRaises(OSError):
            loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False)
        with open(os.path.join(checkout, "b.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "new\n")
        self.assertEqual(self.state(checkout), before)
        self.assertEqual(self.plain(checkout, "branch", "--show-current").stdout.strip(), "work")

    def test_a_refused_checkout_leaves_an_unstaged_edit_of_the_staged_file_alone(self):
        checkout = self.staged_beside_a_branch()
        write(checkout, "b.txt", "new\nand more\n")
        before = self.state(checkout)
        with self.refuse_head(), self.assertRaises(OSError):
            loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False)
        with open(os.path.join(checkout, "b.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "new\nand more\n")
        self.assertEqual(self.state(checkout), before)

    def test_the_same_checkout_that_goes_through_keeps_the_staged_file_on_the_other_branch(self):
        checkout = self.staged_beside_a_branch()
        done = loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.plain(checkout, "branch", "--show-current").stdout.strip(), "other")
        self.assertTrue(os.path.exists(os.path.join(checkout, "b.txt")))
        self.assertEqual(self.plain(checkout, "status", "--porcelain").stdout, "")


if __name__ == "__main__":
    unittest.main()
