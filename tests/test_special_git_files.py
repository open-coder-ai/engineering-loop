"""A git config file (or the .git entry) that is not a regular file is refused, never skipped.

A session that replaces a verify checkout's `.git/config` (or the specs repo's) with a named pipe fed live by a
background writer makes `os.path.isfile` False, so a check that skips what is not a file reports nothing wrong while
git reads the live content from the same path and runs a planted `filter.x.clean` program. Every test plants that
program, asserts the marker is absent and that the refusal names the path, through the real entry points
(`verify_checkout.py status`, `project_verify.is_committed`). A link, a pipe as `config.worktree`, as the gitfile's
target or as `.git` itself, and the original regular-file swap are covered too.
"""
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, write
from test_verify_checkouts_p5c import FILTER, SHOW, Base

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

FEED = ("import sys\nwhile True:\n    with open(sys.argv[1], 'w') as pipe:\n        pipe.write(sys.argv[2])\n")
RUN = ("import os, sys; sys.path.insert(0, os.environ['SCRIPTS']); import loop_paths\n"
       "try:\n"
       "    loop_paths.run_in(sys.argv[1], ['status', '--porcelain'], capture_output=True, check=False, timeout=60)\n"
       "except loop_paths.NotSet as error:\n    print(error, file=sys.stderr); sys.exit(2)\n")
WORKTREE = "\n[extensions]\n\tworktreeConfig = true\n"


class Special(Base):
    """Helpers: a hostile config, a pipe a background writer feeds it through, the refusal asserts."""

    def hostile(self, config):
        """Return the text of a config file with the planted filter added."""
        with open(config, encoding="utf-8") as handle:
            return handle.read() + WORKTREE + FILTER.format(program=self.program)

    def pipe(self, path, text):
        """Make a named pipe at path and a writer that feeds it text for as long as the test runs."""
        if os.path.lexists(path):
            os.remove(path)
        os.mkfifo(path)
        writer = subprocess.Popen([sys.executable, "-c", FEED, path, text], stderr=subprocess.DEVNULL)
        self.addCleanup(writer.wait)
        self.addCleanup(writer.kill)

    def arm(self, folder):
        """Make git in a folder apply the planted filter to a file the status and the hash look at."""
        write(folder, ".gitattributes", "* filter=x\n")
        for name in ("README.md", "status.json"):
            if os.path.exists(os.path.join(folder, name)):
                os.utime(os.path.join(folder, name))

    def refused(self, folder, path, code, out, err):
        """Assert a command refused with its steps to restore, naming the path, and ran nothing."""
        self.assertNothingRan(folder)
        self.assertEqual(code, 2, out + err)
        self.assertIn("To restore", err)
        self.assertIn(path, err)

    def driver_git(self, folder):
        """Run `git status` in a folder through loop_paths.run_in in a fresh process: (code, out, err), code 2 when
        the loop refused it."""
        done = subprocess.run([sys.executable, "-I", "-c", RUN, folder], env={**os.environ}, capture_output=True,
                              text=True, check=False, timeout=90)
        return done.returncode, done.stdout, done.stderr

    def status(self, checkout):
        """Run `verify_checkout.py status` and return (code, out, err)."""
        return self.script("verify_checkout.py", "status", checkout)

    def committed(self, folder):
        """Run project_verify.is_committed on the specs repo in a fresh process; return the process."""
        return subprocess.run([sys.executable, "-I", "-c", SHOW, folder], env={**os.environ}, capture_output=True,
                              text=True, check=False, timeout=60)


class VerifyCheckout(Special):
    """`verify_checkout.py status` on a checkout whose git files are not regular files."""

    def test_a_pipe_as_the_checkouts_config_is_refused_and_runs_nothing(self):
        checkout = self.prepare()
        config = os.path.join(checkout, ".git", "config")
        text = self.hostile(config)
        self.pipe(config, text)
        self.arm(checkout)
        code, out, err = self.status(checkout)
        self.refused(checkout, config, code, out, err)

    def test_a_pipe_as_the_checkouts_config_worktree_is_refused_and_runs_nothing(self):
        checkout = self.prepare()
        config = os.path.join(checkout, ".git", "config")
        with open(config, "a", encoding="utf-8") as handle:
            handle.write(WORKTREE)
        text = FILTER.format(program=self.program)
        self.pipe(os.path.join(checkout, ".git", "config.worktree"), text)
        self.arm(checkout)
        code, out, err = self.status(checkout)
        self.refused(checkout, "config.worktree", code, out, err)

    def link_to(self, target):
        """Replace a fresh checkout's config by a link to a pipe (a writer feeds the hostile config) or a clean file;
        return the checkout and the link."""
        checkout = self.prepare()
        config = os.path.join(checkout, ".git", "config")
        outside = os.path.join(self.scratch, "outside")
        if target == "pipe":
            self.pipe(outside, self.hostile(config))
        else:
            with open(config, encoding="utf-8") as handle:
                write(self.scratch, "outside", handle.read())
        os.remove(config)
        os.symlink(outside, config)
        self.arm(checkout)
        return checkout, config

    def test_a_link_to_a_pipe_as_the_checkouts_config_is_refused_and_runs_nothing(self):
        checkout, config = self.link_to("pipe")
        self.refused(checkout, config, *self.status(checkout))

    def test_a_link_to_a_clean_file_as_the_checkouts_config_is_refused_too(self):
        checkout, config = self.link_to("file")
        self.refused(checkout, config, *self.status(checkout))

    def test_a_pipe_as_the_gitfiles_target_is_refused_and_runs_nothing(self):
        checkout = self.prepare()
        target = os.path.join(checkout, "gitdir-pipe")
        os.mkfifo(target)
        os.rename(os.path.join(checkout, ".git"), os.path.join(self.scratch, "moved-git"))
        write(checkout, ".git", "gitdir: gitdir-pipe\n")
        self.arm(checkout)
        self.refused(checkout, target, *self.driver_git(checkout))

    def test_a_pipe_as_the_dot_git_entry_is_refused_and_runs_nothing(self):
        checkout = self.prepare()
        git = os.path.join(checkout, ".git")
        os.rename(git, os.path.join(self.scratch, "moved-git"))
        os.mkfifo(git)
        self.arm(checkout)
        self.refused(checkout, git, *self.driver_git(checkout))

    def test_a_pipe_as_the_commondir_is_refused_and_runs_nothing(self):
        checkout = self.prepare()
        common = os.path.join(checkout, ".git", "commondir")
        os.mkfifo(common)
        self.arm(checkout)
        self.refused(checkout, common, *self.driver_git(checkout))

    def test_the_original_swap_for_a_regular_file_is_still_refused(self):
        checkout = self.prepare()
        self.swap(checkout)
        code, out, err = self.status(checkout)
        self.refused(checkout, os.path.join(checkout, ".git", "config"), code, out, err)


class SpecsRepo(Special):
    """The specs repo's own git folder, through `project_verify.is_committed` (git runs there with the guard)."""

    def setUp(self):
        """Commit a file the planted filter would clean when git hashes it."""
        super().setUp()
        write(self.specs, "status.json", "{}\n")
        env = {**os.environ}
        subprocess.run(["git", "-C", self.specs, "add", "status.json"], check=True, env=env)
        subprocess.run(["git", "-C", self.specs, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "s"], check=True,
                       env=env)
        self.git = os.path.join(self.specs, ".git")

    def assertRefused(self, done, path):
        """Assert is_committed answered False, ran nothing and did not crash."""
        self.assertNothingRan("project_verify.is_committed")
        self.assertIn("False", done.stdout, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def assertSpecsRefused(self, path):
        """Assert git in the specs repo, through loop_paths.run_in, is refused naming the path and runs nothing."""
        self.refused(self.specs, path, *self.driver_git(self.specs))
        self.assertRefused(self.committed(self.specs), path)

    def test_a_pipe_as_the_specs_config_runs_nothing(self):
        config = os.path.join(self.git, "config")
        self.pipe(config, self.hostile(config))
        self.arm(self.specs)
        self.assertSpecsRefused(config)

    def test_a_pipe_as_the_specs_config_worktree_runs_nothing(self):
        config = os.path.join(self.git, "config")
        with open(config, "a", encoding="utf-8") as handle:
            handle.write(WORKTREE)
        self.pipe(os.path.join(self.git, "config.worktree"), FILTER.format(program=self.program))
        self.arm(self.specs)
        self.assertSpecsRefused("config.worktree")

    def test_a_link_as_the_specs_config_runs_nothing(self):
        config = os.path.join(self.git, "config")
        outside = os.path.join(self.scratch, "outside-pipe")
        self.pipe(outside, self.hostile(config))
        os.remove(config)
        os.symlink(outside, config)
        self.arm(self.specs)
        self.assertSpecsRefused(config)

    def test_a_pipe_as_the_specs_gitfile_target_runs_nothing(self):
        target = os.path.join(self.specs, "gitdir-pipe")
        os.mkfifo(target)
        os.rename(self.git, os.path.join(self.scratch, "moved-git"))
        write(self.specs, ".git", "gitdir: gitdir-pipe\n")
        self.arm(self.specs)
        self.assertSpecsRefused(target)

    def test_a_refused_regular_config_is_a_clean_answer_and_not_a_crash(self):
        with open(os.path.join(self.git, "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        self.arm(self.specs)
        self.assertRefused(self.committed(self.specs), "config")

    def test_the_guard_reads_a_config_pipe_without_blocking(self):
        config = os.path.join(self.git, "config")
        os.remove(config)
        os.mkfifo(config)
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.guard(self.specs)
        self.assertIn(config, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
