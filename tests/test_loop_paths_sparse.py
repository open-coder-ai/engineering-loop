"""A sparse checkout is kept by the loop's git on a private git folder (review C-L item 7): a checkout the loop runs
writes nothing outside the patterns, as plain git does, and the flags in config.worktree count."""
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, write
from test_verify_checkouts_p5c import Base

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=T", "-c", "user.email=t@e.x"]


class Sparse(Base):
    """A verify checkout with a branch `other` that adds files under skip/ and keep/, and a sparse pattern for skip/."""

    def plain(self, folder, *args):
        """Run an unhardened git in a folder (setup and the checks)."""
        return subprocess.run([*GIT, "-C", folder, *args], capture_output=True, text=True, check=True).stdout

    def checkout_with_other(self):
        """Return a verify checkout on branch `work` (no skip/ yet) and a branch `other` whose commit adds skip/ and keep/."""
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "work")
        self.plain(checkout, "checkout", "-q", "-b", "other")
        write(checkout, "skip/f", "f\n")
        write(checkout, "skip/g", "g\n")
        write(checkout, "keep/h", "h\n")
        self.plain(checkout, "add", "-A")
        self.plain(checkout, "commit", "-q", "-m", "other")
        self.plain(checkout, "checkout", "-q", "work")
        return checkout

    def sparse(self, checkout, where="info"):
        """Turn the sparse checkout on, keeping out skip/ (the setting in config, or in config.worktree)."""
        git = os.path.join(checkout, ".git")
        write(git, "info/sparse-checkout", "/*\n!/skip/\n")
        if where == "info":
            self.plain(checkout, "config", "core.sparseCheckout", "true")
        else:
            self.plain(checkout, "config", "extensions.worktreeConfig", "true")
            write(git, "config.worktree", "[core]\n\tsparseCheckout = true\n")

    def skipped_after(self, checkout, runner):
        """Return the files of skip/ on disk after `runner(checkout)` switched to `other`."""
        runner(checkout)
        folder = os.path.join(checkout, "skip")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def loop_checkout(self, checkout):
        """Switch to `other` through the loop's runner."""
        done = loop_paths.run_in(checkout, ["checkout", "-q", "other"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_checkout_the_loop_runs_writes_nothing_outside_the_sparse_patterns(self):
        checkout = self.checkout_with_other()
        self.sparse(checkout)
        self.assertEqual(self.skipped_after(checkout, self.loop_checkout), [])
        self.assertTrue(os.path.exists(os.path.join(checkout, "keep", "h")))

    def test_plain_git_agrees_with_the_loop_on_what_a_sparse_checkout_writes(self):
        checkout = self.checkout_with_other()
        self.sparse(checkout)
        self.assertEqual(self.skipped_after(checkout, lambda folder: self.plain(folder, "checkout", "-q", "other")), [])

    def test_the_flag_in_config_worktree_turns_a_sparse_checkout_on_for_the_loop(self):
        checkout = self.checkout_with_other()
        self.sparse(checkout, where="worktree")
        self.assertEqual(self.skipped_after(checkout, self.loop_checkout), [])
        self.assertEqual(self.plain(checkout, "config", "--get", "extensions.worktreeConfig").strip(), "true")

    def test_a_checkout_with_no_sparse_pattern_still_writes_every_file(self):
        checkout = self.checkout_with_other()
        self.assertEqual(self.skipped_after(checkout, self.loop_checkout), ["f", "g"])

    def test_the_pattern_file_is_the_users_still_and_the_loop_leaves_it_as_it_was(self):
        checkout = self.checkout_with_other()
        self.sparse(checkout)
        self.loop_checkout(checkout)
        with open(os.path.join(checkout, ".git", "info", "sparse-checkout"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "/*\n!/skip/\n")


if __name__ == "__main__":
    unittest.main()
