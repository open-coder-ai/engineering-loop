"""Tests for loop_git.py: a fixed read-only look at one work tree, with a strict repo and ref check."""
import os
import subprocess
import tempfile
import unittest

from helpers import run_script, write


class LoopGit(unittest.TestCase):
    """A repo with two commits, and a folder that is no repo."""

    def setUp(self):
        """Make a repo with a base commit and a head commit, and a plain folder next to it."""
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        self.outer = os.path.realpath(outer.name)
        self.repo = os.path.join(self.outer, "repo")
        os.mkdir(self.repo)
        self.plain = os.path.join(self.outer, "plain")
        os.mkdir(self.plain)
        self.git("init", "-q", "-b", "main")
        write(self.repo, "a.txt", "one\n")
        self.commit("base")
        self.base = self.rev("HEAD")
        write(self.repo, "a.txt", "two\n")
        self.commit("head")
        write(self.repo, "b.txt", "new\n")

    def git(self, *args):
        """Run git in the repo."""
        subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True)

    def commit(self, message):
        """Commit everything with a fixed identity."""
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)

    def rev(self, ref):
        """Return the sha a ref names."""
        return subprocess.run(["git", "-C", self.repo, "rev-parse", ref], check=True, capture_output=True,
                              text=True).stdout.strip()

    def run_git(self, *args):
        """Run loop_git.py and return (exit code, stdout, stderr)."""
        return run_script("loop_git.py", *args)

    def test_status_diff_stat_and_diff_print_what_git_prints(self):
        code, out, _ = self.run_git("status", self.repo)
        self.assertEqual((code, out), (0, "?? b.txt\n"))
        code, out, _ = self.run_git("diff-stat", self.repo, "HEAD~1", "HEAD")
        self.assertEqual(code, 0)
        self.assertIn("a.txt | 2 +-", out)
        code, out, _ = self.run_git("diff", self.repo, self.base, "main")
        self.assertEqual(code, 0)
        self.assertIn("-one", out)
        self.assertIn("+two", out)

    def test_a_folder_that_is_not_the_top_of_a_work_tree_is_refused(self):
        os.mkdir(os.path.join(self.repo, "sub"))
        for folder in (self.plain, os.path.join(self.repo, "sub"), os.path.join(self.outer, "missing"), "/etc", self.outer,
                       os.path.join(self.repo, "a.txt")):
            for args in (("status", folder), ("diff-stat", folder, "HEAD", "HEAD"), ("diff", folder, "HEAD", "HEAD")):
                code, out, err = self.run_git(*args)
                self.assertEqual((code, out), (2, ""), args)
                self.assertIn("not the top folder of a git work tree", err)

    def test_a_symlink_to_the_top_folder_is_the_top_folder(self):
        link = os.path.join(self.outer, "link")
        try:
            os.symlink(self.repo, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        self.assertEqual(self.run_git("status", link)[0], 0)

    def test_a_ref_that_is_not_plain_or_names_no_commit_is_refused(self):
        for ref in ("-x", "--output=/srv/p", "--no-index", "HEAD:a.txt", "a b", "HEAD;id", "$(id)", "$x", "`id`", "{a,b}", "a..b",
                    "HEAD\n", "", "nosuchref", "-", ".hidden", "HEAD^{tree}", "HEAD@{1}"):
            for args in (("diff", self.repo, ref, "HEAD"), ("diff-stat", self.repo, "HEAD", ref)):
                code, out, err = self.run_git(*args)
                self.assertNotEqual(code, 0, args)
                self.assertEqual(out, "", args)
                self.assertTrue(err, args)

    def test_extra_arguments_and_other_subcommands_are_refused(self):
        for args in (("status", self.repo, "--porcelain"), ("diff", self.repo, "HEAD", "HEAD", "--output=x"),
                     ("status", self.repo, "x"), ("log", self.repo), ("ls-tree", self.repo, "HEAD"), ("status",), ()):
            self.assertEqual(self.run_git(*args)[0], 2, args)
        self.assertFalse(os.path.exists(os.path.join(self.outer, "x")))

    def test_a_program_the_repos_own_config_names_is_not_run(self):
        mark = os.path.join(self.outer, "ran")
        script = write(self.outer, "touch.sh", f"#!/bin/sh\ntouch '{mark}'\n")
        os.chmod(script, 0o755)
        self.git("config", "core.fsmonitor", script)
        self.git("config", "diff.external", script)
        self.git("config", "diff.textconv", script)
        write(self.repo, ".gitattributes", "*.txt diff=x\n")
        self.git("config", "diff.x.textconv", script)
        self.git("config", "diff.x.command", script)
        for args in (("status", self.repo), ("diff", self.repo, "HEAD~1", "HEAD"), ("diff-stat", self.repo, "HEAD~1", "HEAD")):
            self.assertEqual(self.run_git(*args)[0], 0, args)
        self.assertFalse(os.path.exists(mark))
