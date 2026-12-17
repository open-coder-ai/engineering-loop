"""A git config file (or the .git entry) that is not a regular file is refused, never skipped.

A session that replaces a verify checkout's `.git/config` (or the specs repo's) with a named pipe fed live by a
background writer makes `os.path.isfile` False, so a check that skips what is not a file reports nothing wrong while
git reads the live content from the same path and runs a planted `filter.x.clean` program. Every test plants that
program, asserts the marker is absent and that the refusal names the path, through the real entry points
(`verify_checkout.py status`, `project_verify.is_committed`). A link, a pipe as `config.worktree`, as the gitfile's
target or as `.git` itself, and the original regular-file swap are covered too.
"""
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

from gate_patch import patch_gate
from helpers import SCRIPTS, write
from test_verify_checkouts_p5c import FILTER, SHOW, Base

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import loop_features  # noqa: E402
import loop_git  # noqa: E402
import preflight  # noqa: E402
from guard_checks import blobs, gitchange  # noqa: E402

FEED = ("import sys\nwhile True:\n    with open(sys.argv[1], 'w') as pipe:\n        pipe.write(sys.argv[2])\n")
RUN = ("import os, sys; sys.path.insert(0, os.environ['SCRIPTS']); import loop_paths\n"
       "try:\n"
       "    loop_paths.run_in(sys.argv[1], ['status', '--porcelain'], capture_output=True, check=False, timeout=60)\n"
       "except loop_paths.NotSet as error:\n    print(error, file=sys.stderr); sys.exit(2)\n")
WORKTREE = "\n[extensions]\n\tworktreeConfig = true\n"


class Special(Base):
    """Helpers: a hostile config, a pipe a background writer feeds it through, the refusal asserts."""

    @staticmethod
    def copy_git(source, target):
        """Copy a git folder or a checkout, leaving out objects/maintenance.lock: git's own background maintenance
        creates and removes it, so it can vanish between the listing and the copy."""
        shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns("maintenance.lock"))

    def hostile(self, config):
        """Return the text of a config file with the planted filter added."""
        with open(config, encoding="utf-8") as handle:
            return handle.read() + WORKTREE + FILTER.format(program=self.program)

    def pipe(self, path, text):
        """Make a named pipe at path and a writer that feeds it text for as long as the test runs."""
        if os.path.lexists(path):
            os.remove(path)
        os.mkfifo(path)
        writer = subprocess.Popen([sys.executable, "-c", FEED, path, text], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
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
        subprocess.run(["git", "-C", self.specs, "-c", "commit.gpgsign=false", "-c", "maintenance.auto=false", "-c",
                        "gc.auto=0", "commit", "-q", "-m", "s"], check=True, env=env)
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


FORMS = (("commondir", "safe \n"), ("commondir", " safe\n"), ("commondir", "benign\nx\n"),
         ("gitfile", "gitdir: safe \n"), ("gitfile", "gitdir:  safe\n"), ("gitfile", "gitdir: safe\nx\n"),
         ("commondir", "safe\u00a0\n"), ("gitfile", "gitdir: safe\u00a0\n"))


class Forms(Special):
    """A gitfile or commondir written so that git reads another folder than a reader that strips blanks and keeps
    the first line: the guard checks the benign folder, git uses the hostile one. Every such form is refused."""

    def plant(self, folder, kind, content):
        """Lay out a benign folder (what a lenient parse names) and a hostile copy (what git reads); write the file."""
        git = os.path.join(folder, ".git")
        named = content[len("gitdir: "):] if kind == "gitfile" else content
        seen_by_git = named[:-1] if named.endswith("\n") else named
        lenient = named.partition("\n")[0].strip()
        base = git if kind == "commondir" else folder
        hostile = os.path.join(base, seen_by_git)
        benign = os.path.join(base, lenient)
        self.copy_git(git, hostile)
        with open(os.path.join(hostile, "config"), "a", encoding="utf-8") as handle:
            handle.write(WORKTREE + FILTER.format(program=self.program))
        if kind == "gitfile":
            os.rename(git, benign)
            write(folder, ".git", content)
        else:
            if not os.path.exists(benign):
                self.copy_git(git, benign)
            write(git, "commondir", content)
        return os.path.join(git, "commondir") if kind == "commondir" else git

    def refuse_in_checkout(self, kind, content):
        """Plant a form in a fresh verify checkout and assert the refusal and that nothing ran."""
        checkout = self.prepare()
        where = self.plant(checkout, kind, content)
        self.arm(checkout)
        self.refused(checkout, where, *self.driver_git(checkout))

    def refuse_in_specs(self, kind, content):
        """Plant a form in the specs repo and assert the refusal and that nothing ran."""
        where = self.plant(self.specs, kind, content)
        self.arm(self.specs)
        self.refused(self.specs, where, *self.driver_git(self.specs))

    def test_a_nul_in_the_gitfile_is_a_refusal_not_a_crash(self):
        checkout = self.prepare()
        os.rename(os.path.join(checkout, ".git"), os.path.join(self.scratch, "moved-git"))
        with open(os.path.join(checkout, ".git"), "wb") as handle:
            handle.write(b"gitdir: a\0b\n")
        code, out, err = self.driver_git(checkout)
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("Traceback", err)
        self.assertIn("To restore", err)

    def test_a_plain_gitfile_and_commondir_are_still_read(self):
        checkout = self.prepare()
        self.assertEqual(loop_paths.git_dirs(checkout), [os.path.join(checkout, ".git")])
        moved = os.path.join(checkout, "real-git")
        os.rename(os.path.join(checkout, ".git"), moved)
        write(checkout, ".git", "gitdir: real-git\n")
        self.assertEqual(loop_paths.git_dirs(checkout), [moved])


class Snapshot(Special):
    """git runs on a private copy of the git folder: what the command did is applied to the real one, a config only
    when it passes the allow-list, and a repository whose config was replaced during a command is refused afterwards."""

    def gitrun(self, checkout, *args, **options):
        """Run git in the checkout through loop_paths.run_in; return the finished process."""
        return loop_paths.run_in(checkout, list(args), capture_output=True, text=True, check=False, **options)

    def test_a_commit_a_branch_and_a_remote_survive_the_private_copy(self):
        checkout = self.prepare()
        write(checkout, "new.txt", "x\n")
        self.gitrun(checkout, "add", "new.txt")
        self.gitrun(checkout, "-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-qm", "n")
        self.gitrun(checkout, "branch", "other")
        self.gitrun(checkout, "remote", "set-url", "origin", "/nonexistent")
        real = os.path.join(checkout, ".git")
        log = subprocess.run(["git", "--git-dir", real, "log", "--oneline", "-1"], capture_output=True, text=True,
                             check=False).stdout
        self.assertIn("n", log)
        branches = subprocess.run(["git", "--git-dir", real, "branch", "--list", "other"], capture_output=True,
                                  text=True, check=False).stdout
        self.assertIn("other", branches)
        self.assertEqual(self.gitrun(checkout, "config", "--get", "remote.origin.url").stdout.strip(), "/nonexistent")

    def test_a_setting_outside_the_allow_list_a_command_writes_is_refused_and_not_applied(self):
        checkout = self.prepare()
        with self.assertRaises(loop_paths.NotSet):
            self.gitrun(checkout, "config", "filter.x.clean", self.program)
        with open(os.path.join(checkout, ".git", "config"), encoding="utf-8") as handle:
            self.assertNotIn("filter", handle.read())

    def test_a_ref_changed_meanwhile_is_not_overwritten(self):
        checkout = self.prepare()
        ref = os.path.join(checkout, ".git", "refs", "heads", "side")
        head = self.gitrun(checkout, "rev-parse", "HEAD").stdout.strip()
        real = subprocess.run

        def changed(*args, **options):
            done = real(*args, **options)
            write(os.path.join(checkout, ".git"), "refs/heads/side", "0" * 40 + "\n")
            return done
        with mock.patch.object(loop_paths.subprocess, "run", changed):
            with self.assertRaises(loop_paths.NotSet) as caught:
                self.gitrun(checkout, "update-ref", "refs/heads/side", head, "-m", "x")
        self.assertIn(ref, str(caught.exception))

    def test_a_config_replaced_during_a_command_quarantines_the_repository(self):
        checkout = self.prepare()
        config = os.path.join(checkout, ".git", "config")
        real = subprocess.run

        def replaced(*args, **options):
            done = real(*args, **options)
            with open(config, encoding="utf-8") as handle:
                text = handle.read()
            os.replace(write(checkout, ".git/tmp-config", text), config)
            return done
        with mock.patch.object(loop_paths.subprocess, "run", replaced):
            with self.assertRaises(loop_paths.NotSet) as caught:
                self.gitrun(checkout, "status", "--porcelain")
        self.assertIn("replaced while git ran", str(caught.exception))
        with self.assertRaises(loop_paths.NotSet) as later:  # every later command is refused, however clean
            self.gitrun(checkout, "status", "--porcelain")
        self.assertIn("replaced while git ran", str(later.exception))
        loop_paths.specs_git(checkout, fresh=True)  # the driver cloned it again
        self.assertEqual(self.gitrun(checkout, "status", "--porcelain").returncode, 0)

    def test_a_merge_that_stops_on_a_conflict_is_refused_and_applies_nothing(self):
        checkout = self.prepare()
        who = ["-c", "user.name=T", "-c", "user.email=t@e.x"]
        self.gitrun(checkout, "checkout", "-q", "-b", "left")
        write(checkout, "README.md", "left\n")
        self.gitrun(checkout, *who, "commit", "-qam", "left")
        self.gitrun(checkout, "checkout", "-q", "-b", "right", "HEAD~1")
        write(checkout, "README.md", "right\n")
        self.gitrun(checkout, *who, "commit", "-qam", "right")
        before = {name: subprocess.run(["git", "-C", checkout, *args], capture_output=True, text=True, check=False).stdout
                  for name, args in (("head", ("rev-parse", "HEAD")), ("status", ("status", "--porcelain")),
                                     ("refs", ("for-each-ref",)))}
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        with self.assertRaises(loop_paths.NotSet) as caught:
            self.gitrun(checkout, *who, "merge", "left")
        self.assertIn("in progress", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(checkout, ".git", "MERGE_HEAD")))
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), text, "no conflict markers are left in the work tree")
        after = {name: subprocess.run(["git", "-C", checkout, *args], capture_output=True, text=True, check=False).stdout
                 for name, args in (("head", ("rev-parse", "HEAD")), ("status", ("status", "--porcelain")),
                                    ("refs", ("for-each-ref",)))}
        self.assertEqual(after, before)

    def test_git_is_given_a_private_git_dir_not_the_checkouts(self):
        checkout = self.prepare()
        seen = self.gitrun(checkout, "rev-parse", "--absolute-git-dir").stdout.strip()
        self.assertNotIn(checkout, seen)
        self.assertFalse(os.path.exists(seen), "the private folder is deleted after the command")

    def test_a_command_that_keeps_state_in_the_git_folder_is_refused(self):
        checkout = self.prepare()
        with self.assertRaises(loop_paths.NotSet):
            self.gitrun(checkout, "worktree", "list")


class NeverHangs(Special):
    """A pipe where git reads a file the snapshot copies is a refusal; a command that never ends times out; a pipe in
    the account's config includes is a refusal."""

    def test_a_pipe_as_head_is_a_refusal_not_a_hang(self):
        checkout = self.prepare()
        loop_paths.account_args(checkout)  # asked while HEAD is whole: that read is bounded on its own (10 seconds)
        head = os.path.join(checkout, ".git", "HEAD")
        os.remove(head)
        os.mkfifo(head)
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        self.assertIn(head, str(caught.exception))

    def test_a_command_that_never_ends_times_out(self):
        checkout = self.prepare()
        pipe = os.path.join(self.scratch, "never")
        os.mkfifo(pipe)
        descriptor = os.open(pipe, os.O_RDWR)
        self.addCleanup(os.close, descriptor)
        with mock.patch.object(loop_paths, "GIT_LIMIT", 2):
            with self.assertRaises(subprocess.TimeoutExpired):
                loop_paths.run_in(checkout, ["hash-object", "--stdin"], stdin=descriptor, capture_output=True)

    def test_a_pipe_reached_through_an_include_of_the_account_config_is_a_refusal(self):
        checkout = self.prepare()
        account = os.path.join(self.scratch, "account")
        os.makedirs(account)
        pipe = os.path.join(account, "inc")
        os.mkfifo(pipe)
        write(account, ".gitconfig", f"[include]\n\tpath = {pipe}\n")
        loop_paths.ACCOUNT.clear()
        self.addCleanup(loop_paths.ACCOUNT.clear)
        with mock.patch.dict(os.environ, {"HOME": account, "XDG_CONFIG_HOME": os.path.join(account, "x")}):
            with self.assertRaises(loop_paths.NotSet) as caught:
                loop_paths.account_args(checkout)
        self.assertIn("account", str(caught.exception))


class LinksInTheGitFolder(Special):
    """Sync-back never follows a link at any level of refs/ or objects/, and HEAD is read as the loop carries it."""

    def swapped(self, checkout, swap):
        """Return a stand-in for subprocess.run that calls `swap` once git has finished, before anything is synced."""
        real = subprocess.run

        def run(*args, **options):
            done = real(*args, **options)
            swap()
            return done
        return run

    def test_refs_heads_replaced_by_a_link_mid_command_writes_nothing_outside(self):
        checkout = self.prepare()
        heads = os.path.join(checkout, ".git", "refs", "heads")
        outside = os.path.join(self.scratch, "outside-refs")
        os.makedirs(outside)

        def swap():
            shutil.rmtree(heads)
            os.symlink(outside, heads)
        with mock.patch.object(loop_paths.subprocess, "run", self.swapped(checkout, swap)):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_in(checkout, ["branch", "loop/b1"], capture_output=True, check=False)
        self.assertEqual(os.listdir(outside), [])

    def test_a_ref_folder_replaced_by_a_link_mid_command_writes_nothing_outside(self):
        checkout = self.prepare()
        loop_paths.run_in(checkout, ["branch", "loop/b0"], capture_output=True, check=False)
        folder = os.path.join(checkout, ".git", "refs", "heads", "loop")
        outside = os.path.join(self.scratch, "outside-loop")
        os.makedirs(outside)

        def swap():
            shutil.rmtree(folder)
            os.symlink(outside, folder)
        with mock.patch.object(loop_paths.subprocess, "run", self.swapped(checkout, swap)):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_in(checkout, ["branch", "loop/b2"], capture_output=True, check=False)
        self.assertEqual(os.listdir(outside), [])

    def test_an_object_folder_replaced_by_a_link_mid_command_writes_nothing_outside(self):
        checkout = self.prepare()
        write(checkout, "added.txt", "object\n")
        objects = os.path.join(checkout, ".git", "objects")
        outside = os.path.join(self.scratch, "outside-objects")
        os.makedirs(outside)
        blob = subprocess.run(["git", "-C", checkout, "hash-object", "added.txt"], capture_output=True, text=True,
                              check=False).stdout.strip()

        def swap():
            os.symlink(outside, os.path.join(objects, blob[:2]))
        with mock.patch.object(loop_paths.subprocess, "run", self.swapped(checkout, swap)):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_in(checkout, ["add", "added.txt"], capture_output=True, check=False)
        self.assertEqual(os.listdir(outside), [])

    def test_a_hostile_head_is_refused_and_no_ref_is_written_outside(self):
        checkout = self.prepare()
        write(os.path.join(checkout, ".git"), "HEAD", "ref: refs/heads/../../../../escaped\n")
        write(checkout, "x.txt", "x\n")
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(checkout, ["-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-qam", "m"],
                              capture_output=True, check=False)
        self.assertIn("HEAD", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(checkout), "escaped")))

    def private_folder(self):
        """Return the private git folder of the command that is running (the one folder in SNAPSHOTS)."""
        return next(iter(loop_paths.SNAPSHOTS))

    def test_a_watcher_swapping_the_private_refs_folder_for_a_link_gets_nothing_synced(self):
        checkout = self.prepare()
        outside = os.path.join(self.scratch, "private-outside")
        os.makedirs(outside)
        write(outside, "loop/b9", "0" * 40 + "\n")

        def swap():
            heads = os.path.join(self.private_folder(), "refs", "heads")
            shutil.rmtree(heads)
            os.symlink(outside, heads)
        with mock.patch.object(loop_paths.subprocess, "run", self.swapped(checkout, swap)):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_in(checkout, ["branch", "loop/b3"], capture_output=True, check=False)
        self.assertFalse(os.path.exists(os.path.join(checkout, ".git", "refs", "heads", "loop", "b9")))

    def test_a_watcher_swapping_a_private_object_folder_for_a_link_gets_nothing_synced(self):
        checkout = self.prepare()
        write(checkout, "added2.txt", "object two\n")
        blob = subprocess.run(["git", "-C", checkout, "hash-object", "added2.txt"], capture_output=True, text=True,
                              check=False).stdout.strip()
        outside = os.path.join(self.scratch, "private-outside-objects")
        os.makedirs(os.path.join(outside))
        write(outside, "x" * 38, "planted\n")

        def swap():
            folder = os.path.join(self.private_folder(), "objects", blob[:2])
            shutil.rmtree(folder)
            os.symlink(outside, folder)
        with mock.patch.object(loop_paths.subprocess, "run", self.swapped(checkout, swap)):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_in(checkout, ["add", "added2.txt"], capture_output=True, check=False)
        self.assertFalse(os.path.exists(os.path.join(checkout, ".git", "objects", blob[:2], "x" * 38)))

    def test_a_pipe_as_objects_info_alternates_is_refused_before_git_runs(self):
        checkout = self.prepare()
        loop_paths.account_args(checkout)  # asked while the folder is whole: that read is bounded on its own (10 seconds)
        info = os.path.join(checkout, ".git", "objects", "info")
        os.makedirs(info, exist_ok=True)
        os.mkfifo(os.path.join(info, "alternates"))
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        self.assertIn("alternates", str(caught.exception))


class NestedRepositories(Special):
    """A repository (or a gitlink with one) inside a verify checkout runs the driver's git on its config: refused."""

    def plant(self, checkout):
        """Put a nested repository with a planted filter and a gitlink to it into the checkout; return its path."""
        nested = os.path.join(checkout, "sub")
        subprocess.run(["git", "init", "-q", nested], check=True)
        write(nested, "a.txt", "a\n")
        with open(os.path.join(nested, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        write(nested, ".gitattributes", "* filter=x\n")
        write(checkout, ".gitattributes", "* filter=x\n")
        return nested

    def test_status_diff_and_add_in_a_checkout_with_a_nested_repository_run_nothing(self):
        checkout = self.prepare()
        nested = self.plant(checkout)
        for args in (["status", "--porcelain"], ["diff"], ["add", "-A"]):
            with self.subTest(args=args):
                with self.assertRaises(loop_paths.NotSet) as caught:
                    loop_paths.run_in(checkout, args, capture_output=True, check=False)
                self.assertIn(os.path.join(nested, ".git"), str(caught.exception))
                self.assertNothingRan(" ".join(args))


    def test_a_nested_repository_that_appears_after_the_guard_looked_runs_nothing(self):
        checkout = self.prepare()
        nested = self.plant(checkout)  # a repository with a planted filter, inside the work tree
        subprocess.run(["git", "-C", nested, "-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-qam", "n"],
                       capture_output=True, check=False)
        subprocess.run(["git", "-C", nested, "add", "-A"], capture_output=True, check=False, env={**os.environ})
        subprocess.run(["git", "-C", nested, "-c", "user.name=T", "-c", "user.email=t@e.x", "-c", "filter.x.clean=cat",
                        "commit", "-qm", "n"], capture_output=True, check=False)
        sha = subprocess.run(["git", "-C", nested, "rev-parse", "HEAD"], capture_output=True, text=True,
                             check=False).stdout.strip()
        subprocess.run(["git", "-C", checkout, "update-index", "--add", "--cacheinfo", f"160000,{sha},sub"], check=True)
        if os.path.exists(self.marker):
            os.remove(self.marker)  # the setup above ran the planted filter itself
        for args in (["status", "--porcelain"], ["diff"], ["add", "-A"], ["commit", "-qam", "x"]):
            with self.subTest(args=args):
                with mock.patch.object(loop_paths, "nested_repo", return_value=None):  # it appeared after the guard
                    try:
                        loop_paths.run_in(checkout, ["-c", "user.name=T", "-c", "user.email=t@e.x", *args],
                                          capture_output=True, check=False)
                    except loop_paths.NotSet as error:  # add and commit refuse while the index holds a gitlink
                        self.assertIn("gitlink", str(error))
                self.assertNothingRan(" ".join(args))

class Limits(Special):
    """A big index still works, GIT_ATTR_SOURCE never reaches git, and a conflicting pull is a Failed, not a crash."""

    def test_a_repository_with_a_1_25_mb_index_still_runs_git(self):
        checkout = self.prepare()
        for number in range(14000):
            write(checkout, f"bulk/d{number % 40}/f{number}.txt", f"{number}\n")
        subprocess.run(["git", "-C", checkout, "add", "-A"], check=True, env={**os.environ})
        size = os.path.getsize(os.path.join(checkout, ".git", "index"))
        self.assertGreater(size, 1 << 20)
        done = loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("bulk/", done.stdout)

    def test_git_attr_source_in_the_environment_never_reaches_git(self):
        checkout = self.prepare()
        with mock.patch.dict(os.environ, {"GIT_ATTR_SOURCE": "HEAD"}):
            made = set(loop_paths.SNAPSHOTS)
            argv, env = loop_paths.harden(["git", "-C", checkout, "status"], None, None, snapshot=True)
            loop_paths.ender(made)(False)
        self.assertNotIn("GIT_ATTR_SOURCE", env)
        self.assertNotIn("GIT_ATTR_SOURCE", loop_paths.specs_env({"GIT_ATTR_SOURCE": "HEAD"}))

    def test_a_conflicting_pull_in_the_specs_repo_is_a_failed_not_a_crash(self):
        remote = os.path.join(self.scratch, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        other = os.path.join(self.scratch, "other")
        who = ["-c", "user.name=T", "-c", "user.email=t@e.x", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "clone", "-q", remote, other], check=True, capture_output=True)
        write(other, "claim.md", "base\n")
        for args in (["add", "-A"], [*who, "commit", "-qm", "base"], ["push", "-q", "origin", "HEAD:main"]):
            subprocess.run(["git", "-C", other, *args], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.specs, "remote", "add", "origin", remote], check=True)
        subprocess.run(["git", "-C", self.specs, "fetch", "-q", "origin"], check=True)
        subprocess.run(["git", "-C", self.specs, *who, "checkout", "-q", "-B", "main", "origin/main"], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", self.specs, "branch", "-q", "--set-upstream-to=origin/main"], check=True)
        write(other, "claim.md", "theirs\n")
        for args in ([*who, "commit", "-qam", "theirs"], ["push", "-q", "origin", "HEAD:main"]):
            subprocess.run(["git", "-C", other, *args], check=True, capture_output=True)
        write(self.specs, "claim.md", "ours\n")
        for args in (["add", "-A"], [*who, "commit", "-qm", "ours"]):
            subprocess.run(["git", "-C", self.specs, *args], check=True, capture_output=True)
        before = subprocess.run(["git", "-C", self.specs, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        with self.assertRaises(loop_features.Failed) as caught:
            loop_features.sync_down({"specs": self.specs})
        self.assertIn("did not merge", str(caught.exception))
        after = subprocess.run(["git", "-C", self.specs, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        self.assertEqual(after, before)
        with open(os.path.join(self.specs, "claim.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "ours\n", "no conflict markers are left in the work tree")


class Resources(Special):
    """A sync-back that is refused or fails never leaves a ref, HEAD or index naming an object that is not there; every
    driver git has a deadline over the whole call; a pipe where git reads is refused before any git runs."""

    def bare_remote_with(self, size):
        """Make a bare remote of the specs repo whose branch gets one more commit, a random file of `size` bytes;
        return (remote, branch)."""
        branch = subprocess.run(["git", "-C", self.specs, "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        remote = os.path.join(self.scratch, "remote.git")
        subprocess.run(["git", "clone", "-q", "--bare", self.specs, remote], check=True, capture_output=True)
        other = os.path.join(self.scratch, "other")
        subprocess.run(["git", "clone", "-q", remote, other], check=True, capture_output=True)
        with open(os.path.join(other, "big.bin"), "wb") as handle:
            handle.write(os.urandom(size))
        who = ["-c", "user.name=T", "-c", "user.email=t@e.x", "-c", "commit.gpgsign=false"]
        for args in (["add", "-A"], [*who, "commit", "-qm", "big"], ["push", "-q", "origin", f"HEAD:{branch}"]):
            subprocess.run(["git", "-C", other, *args], check=True, capture_output=True)
        loop_paths.trust_local(remote)
        return remote, branch

    def healthy(self):
        """Assert the specs repo's own git still answers: status and a connectivity check."""
        for args in (["status", "--porcelain"], ["fsck", "--connectivity-only"]):
            done = subprocess.run(["git", "-C", self.specs, *args], capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, f"git {args[0]}: {done.stderr}")

    def test_a_large_object_is_copied_and_no_cap_refuses_it_after_git_ran(self):
        remote, branch = self.bare_remote_with(3 << 20)
        with mock.patch.object(loop_paths, "COPY_LIMIT", 1 << 20):  # the cap of the small files, far below the object
            done = loop_paths.run_in(self.specs, ["pull", "--ff-only", remote, branch], capture_output=True,
                                     text=True, check=False, timeout=180)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.specs, "big.bin")))
        self.healthy()

    def test_a_refusal_after_git_ran_puts_refs_head_index_and_the_work_tree_back(self):
        remote, branch = self.bare_remote_with(2 << 20)
        before = subprocess.run(["git", "-C", self.specs, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        for failing in ("objects", "changes"):
            with self.subTest(refused=failing):
                with mock.patch.object(loop_paths.Snapshot, failing, side_effect=loop_paths.NotSet("refused for the test")):
                    with self.assertRaises(loop_paths.NotSet):
                        loop_paths.run_in(self.specs, ["pull", "--ff-only", remote, branch], capture_output=True,
                                          check=False, timeout=180)
                after = subprocess.run(["git", "-C", self.specs, "rev-parse", "HEAD"], capture_output=True,
                                       text=True).stdout
                self.assertEqual(after, before)
                self.assertFalse(os.path.exists(os.path.join(self.specs, "big.bin")), "the work tree is as before")
                self.healthy()

    def test_the_whole_call_has_one_deadline_snapshot_included(self):
        refs = os.path.join(self.specs, ".git", "refs", "heads")
        head = subprocess.run(["git", "-C", self.specs, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        for number in range(6000):
            write(refs, f"bulk/b{number}", head)
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            loop_paths.run_in(self.specs, ["status", "--porcelain"], capture_output=True, check=False, timeout=0.05)
        self.assertLess(time.monotonic() - started, 2.0)

    def test_a_pipe_as_head_is_refused_at_once_before_any_git_runs(self):
        checkout = self.prepare()
        head = os.path.join(checkout, ".git", "HEAD")
        os.remove(head)
        os.mkfifo(head)
        started = time.monotonic()
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn(head, str(caught.exception))

    def test_refs_nested_a_thousand_deep_are_a_refusal_not_a_recursion_error(self):
        checkout = self.prepare()
        descriptor = os.open(os.path.join(checkout, ".git", "refs", "heads"), os.O_RDONLY | os.O_DIRECTORY)
        for _ in range(1100):  # one level at a time: os.makedirs itself recurses
            os.mkdir("a", dir_fd=descriptor)
            following = os.open("a", os.O_RDONLY | os.O_DIRECTORY, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = following
        os.close(descriptor)
        self.addCleanup(self.remove_deep, os.path.join(checkout, ".git", "refs", "heads", "a"))
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        self.assertIn("deeper", str(caught.exception))

    @staticmethod
    def remove_deep(top):
        """Remove a folder nested a thousand deep from the bottom up (shutil.rmtree recurses and would fail)."""
        chain = [os.open(top, os.O_RDONLY | os.O_DIRECTORY)]
        while True:
            try:
                chain.append(os.open("a", os.O_RDONLY | os.O_DIRECTORY, dir_fd=chain[-1]))
            except OSError:
                break
        for depth in range(len(chain) - 1, 0, -1):
            os.close(chain[depth])
            os.rmdir("a", dir_fd=chain[depth - 1])
        os.close(chain[0])
        os.rmdir(top)

    def test_a_config_grown_past_the_cap_during_a_command_says_so(self):
        checkout = self.prepare()
        config = os.path.join(checkout, ".git", "config")
        real = subprocess.run

        def grow(*args, **options):
            done = real(*args, **options)
            with open(config, "a", encoding="utf-8") as handle:
                handle.write("# " + "x" * 80 + "\n" * 1 + ("# " + "y" * 80 + "\n") * 14000)
            return done
        with mock.patch.object(loop_paths.subprocess, "run", grow):
            with self.assertRaises(loop_paths.NotSet) as caught:
                loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        self.assertIn("exceeds", str(caught.exception))

    def test_a_pipe_where_a_blob_should_be_makes_the_blob_reader_give_up_and_kill_git(self):
        write(self.repo, "blobfile.txt", "kept\n")
        subprocess.run(["git", "-C", self.repo, "add", "blobfile.txt"], check=True, env={**os.environ})
        sha = subprocess.run(["git", "-C", self.repo, "hash-object", "-w", "blobfile.txt"], capture_output=True,
                             text=True, check=True).stdout.strip()
        loose = os.path.join(self.repo, ".git", "objects", sha[:2], sha[2:])
        os.remove(loose)
        os.mkfifo(loose)
        reader = blobs.Blobs(["git"], self.repo, {k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
        self.addCleanup(reader.close)
        started = time.monotonic()
        with mock.patch.object(blobs, "DEADLINE", 1):
            answer = reader.get(sha, 1 << 20)
        self.assertEqual(answer, (None, "unreadable"))
        self.assertLess(time.monotonic() - started, 4.0)
        for process in (reader.size, reader.body):
            process.wait(timeout=5)
            self.assertIsNotNone(process.returncode)


class Regressions(Special):
    """What the snapshot must not change against the real git folder (found by a second review)."""

    GIT = ["git", "-c", "user.name=T", "-c", "user.email=t@e.x", "-c", "commit.gpgsign=false", "-c",
           "maintenance.auto=false", "-c", "gc.auto=0"]

    def plain(self, folder, *args, check=True):
        """Run an unhardened git in a folder (test setup)."""
        return subprocess.run([*self.GIT, "-C", folder, *args], capture_output=True, text=True, check=check,
                              env={**os.environ})

    def test_a_branch_renamed_into_a_folder_and_back_keeps_head_and_the_commit(self):
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "topic")
        for old, new in (("topic", "topic/child"), ("topic/child", "topic"), ("topic", "topic/deeper/child")):
            with self.subTest(rename=f"{old} -> {new}"):
                done = loop_paths.run_in(checkout, ["branch", "-m", old, new], capture_output=True, text=True,
                                         check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.plain(checkout, "rev-parse", "--verify", "HEAD", check=False).returncode, 0)
                self.assertEqual(self.plain(checkout, "symbolic-ref", "HEAD").stdout.strip(), f"refs/heads/{new}")
                self.assertEqual(self.plain(checkout, "fsck", "--connectivity-only", check=False).returncode, 0)

    def test_a_modified_file_inside_a_registered_submodule_is_never_reported_clean(self):
        library = os.path.join(self.scratch, "library")
        os.makedirs(library)
        self.plain(library, "init", "-q")
        write(library, "part.txt", "one\n")
        self.plain(library, "add", "-A")
        self.plain(library, "commit", "-qm", "library")
        self.plain(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", library, "component")
        self.plain(self.repo, "commit", "-qm", "register the submodule")
        write(os.path.join(self.repo, "component"), "part.txt", "two\n")
        self.assertIn("component", self.plain(self.repo, "status", "--porcelain").stdout)
        for call in (lambda: loop_git.git(self.repo, "status", "--porcelain"),
                     lambda: gitchange.run_git(self.repo, "status", "--porcelain", check=False)):
            try:
                done = call()
            except SystemExit:
                continue  # refused: better than a wrong clean
            self.assertIn("component", getattr(done, "stdout", b"").decode() if isinstance(done.stdout, bytes)
                          else done.stdout, "a modified submodule must not read as clean")

    def test_a_sha256_repository_answers_rev_parse_through_every_call_site(self):
        folder = os.path.join(self.scratch, "sha256repo")
        os.makedirs(folder)
        self.plain(folder, "init", "-q", "--object-format=sha256")
        write(folder, "a.txt", "a\n")
        self.plain(folder, "add", "-A")
        self.plain(folder, "commit", "-qm", "m")
        expected = self.plain(folder, "rev-parse", "--verify", "HEAD").stdout.strip()
        self.assertEqual(len(expected), 64)
        self.assertEqual(loop_git.git(folder, "rev-parse", "--verify", "HEAD").stdout.strip(), expected)
        self.assertEqual(preflight.run(["git", "rev-parse", "--verify", "HEAD"], folder, timeout=60)[1].strip(), expected)
        self.assertEqual(gitchange.run_git(folder, "rev-parse", "--verify", "HEAD").stdout.decode().strip(), expected)

    def sha256_run(self, folder, hardened, *args):
        """Run one git command in a sha256 repository natively or through the loop; return (code, state after)."""
        identity = ["-c", "user.name=T", "-c", "user.email=t@e.x", "-c", "commit.gpgsign=false"]
        if hardened:
            try:
                done = loop_git.git(folder, *identity, *args)
                code = done.returncode
            except SystemExit:
                code = "refused"
        else:
            code = self.plain(folder, *args, check=False).returncode
        state = self.plain(folder, "status", "--porcelain", check=False).stdout
        tree = self.plain(folder, "rev-parse", "HEAD^{tree}", check=False).stdout.strip()
        branch = self.plain(folder, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip()
        return code, state, tree, branch

    def sha256_world(self, name):
        folder = os.path.join(self.scratch, name)
        os.makedirs(folder)
        self.plain(folder, "init", "-q", "--object-format=sha256", "-b", "main")
        write(folder, "a.txt", "a\n")
        write(folder, "b.txt", "b\n")
        self.plain(folder, "add", "-A")
        self.plain(folder, "commit", "-qm", "one")
        self.plain(folder, "checkout", "-q", "-b", "side")
        write(folder, "c.txt", "c\n")
        self.plain(folder, "add", "-A")
        self.plain(folder, "commit", "-qm", "side")
        self.plain(folder, "checkout", "-q", "main")
        return folder

    def test_a_sha256_repository_gives_the_same_answers_as_native_git_for_every_command_the_loop_runs(self):
        steps = (("status", "--porcelain"), ("diff",), ("add", "a.txt"), ("commit", "-qm", "two"),
                 ("checkout", "-q", "-b", "topic"), ("cherry-pick", "side"), ("checkout", "-q", "main"),
                 ("merge", "--no-edit", "side"), ("reset", "-q", "--hard", "HEAD~1"), ("rm", "-q", "b.txt"),
                 ("status", "--porcelain"))
        native, loop = self.sha256_world("native256"), self.sha256_world("loop256")
        for number, step in enumerate(steps):
            if step[0] == "commit":
                write(native, "a.txt", "changed\n")
                write(loop, "a.txt", "changed\n")
                self.plain(native, "add", "a.txt")
                self.plain(loop, "add", "a.txt")
            with self.subTest(step=" ".join(step)):
                self.assertEqual(self.sha256_run(loop, True, *step), self.sha256_run(native, False, *step))

    def test_an_index_the_loop_cannot_read_to_the_end_is_never_called_clean_or_conflicted(self):
        self.assertEqual(loop_paths.scan_index(b"DIRC" + bytes(8) + b"\x00" * 5, 32)[2], False)
        with_gitlink = loop_paths.scan_index
        folder = self.sha256_world("unread256")
        index = os.path.join(folder, ".git", "index")
        with open(index, "rb") as handle:
            data = handle.read()
        self.assertEqual(with_gitlink(data, 32), (False, False, True))
        self.assertEqual(with_gitlink(data[:len(data) // 2], 32)[2], False)

    def held_lock(self, checkout):
        """Hold the loop's lock for a repository's git folder, as another writer would; return the descriptor."""
        return loop_paths.take_lock(os.path.realpath(os.path.join(checkout, ".git")), "add")

    def test_a_lock_wait_counts_against_the_time_limit_of_a_preflight_call(self):
        checkout = self.prepare()
        descriptor = self.held_lock(checkout)
        try:
            began = time.monotonic()
            code, text = preflight.run(["git", "add", "-A"], checkout, timeout=2)
            self.assertLess(time.monotonic() - began, 6)
            self.assertIsNone(code)
            self.assertIn("did not finish", text)
        finally:
            os.close(descriptor)

    def test_a_lock_wait_counts_against_the_gates_clock(self):
        import loop_gate
        checkout = self.prepare()
        descriptor = self.held_lock(checkout)
        try:
            began = time.monotonic()
            with self.assertRaises((subprocess.TimeoutExpired, loop_gate.OutOfTime)):
                with loop_gate.within(2):
                    subprocess.run(["git", "-C", checkout, "add", "-A"], capture_output=True, check=False)
            self.assertLess(time.monotonic() - began, 6)
        finally:
            os.close(descriptor)

    def test_a_pipe_in_place_of_head_is_refused_before_git_runs_by_every_call_site(self):
        checkout = self.prepare()
        head = os.path.join(checkout, ".git", "HEAD")
        os.remove(head)
        os.mkfifo(head)
        began = time.monotonic()
        with self.assertRaises(SystemExit):
            loop_git.git(checkout, "rev-parse", "HEAD")
        code, text = preflight.run(["git", "rev-parse", "HEAD"], checkout, timeout=20)
        self.assertIsNone(code, text)
        with self.assertRaises(SystemExit):
            gitchange.run_git(checkout, "rev-parse", "HEAD")
        self.assertLess(time.monotonic() - began, 20)

    def gitlinked(self):
        """A verify checkout (untrusted) whose index holds a gitlink to a commit not checked out (an uninitialised
        submodule)."""
        folder = self.prepare()
        commit = self.plain(folder, "rev-parse", "HEAD").stdout.strip()
        self.plain(folder, "update-index", "--add", "--cacheinfo", f"160000,{commit},component")
        return folder

    def ask(self, folder, *args):
        """Run a git command in an untrusted checkout through the loop; return its exit code or "refused"."""
        try:
            return loop_paths.run_in(folder, list(args), capture_output=True, text=True, check=False).returncode
        except loop_paths.NotSet:
            return "refused"

    def test_an_uninitialised_gitlink_is_refused_for_the_listed_commands_exactly_as_an_initialised_one_is(self):
        folder = self.gitlinked()
        for word in ("status", "diff", "add", "commit", "checkout", "reset", "rm", "merge"):
            with self.subTest(word=word):
                self.assertEqual(self.ask(folder, word), "refused")
        self.assertEqual(self.ask(folder, "log", "--oneline"), 0)
        self.assertEqual(self.ask(folder, "diff", "--cached"), 0)

    def test_a_diff_is_exempt_from_the_gitlink_refusal_only_when_it_cannot_look_into_the_work_tree(self):
        folder = self.gitlinked()
        head = self.plain(folder, "rev-parse", "HEAD").stdout.strip()
        for args in (("--cached", "--stat"), ("--staged",), (head, head), ("--stat", head, head),
                     ("--name-only", head, head), (head, head, "--"), (head, head, "--", "a.txt")):
            with self.subTest(exempt=args):
                self.assertEqual(self.ask(folder, "diff", *args), 0)
        for args in ((), ("--raw",), ("--raw", "HEAD"), ("--stat", "--raw"), ("HEAD",), ("HEAD", "--", "--raw")):
            with self.subTest(refused=args):
                self.assertEqual(self.ask(folder, "diff", *args), "refused")

    def test_the_user_s_own_work_checkout_with_a_clean_submodule_keeps_status_and_diff(self):
        library = os.path.join(self.scratch, "lib10")
        os.makedirs(library)
        self.plain(library, "init", "-q")
        write(library, "part.txt", "one\n")
        self.plain(library, "add", "-A")
        self.plain(library, "commit", "-qm", "library")
        work = os.path.join(self.scratch, "work10")
        os.makedirs(work)
        self.plain(work, "init", "-q", "-b", "main")
        write(work, "a.txt", "a\n")
        self.plain(work, "add", "-A")
        self.plain(work, "commit", "-qm", "one")
        self.plain(work, "-c", "protocol.file.allow=always", "submodule", "add", "-q", library, "component")
        self.plain(work, "commit", "-qm", "submodule")
        write(work, "a.txt", "changed\n")
        for args in (("status", "--porcelain"), (*loop_git.DIFF,), (*loop_git.DIFF, "--stat")):
            with self.subTest(args=args):
                self.assertEqual(loop_git.git(work, *args).stdout, self.plain(work, *args[:1], *args[1:]).stdout
                                 if args[0] == "status" else self.plain(work, "diff", *args[1:]).stdout)

    def test_a_symbolic_ref_that_writes_a_ref_is_serialised_and_takes_the_lock(self):
        checkout = self.prepare()
        descriptor = loop_paths.take_lock(os.path.realpath(os.path.join(checkout, ".git")), "symbolic-ref")
        try:
            self.assertNotIn("symbolic-ref", loop_paths.READERS)
            began = time.monotonic()
            code, text = preflight.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], checkout, timeout=2)
            self.assertLess(time.monotonic() - began, 6)
            self.assertIsNone(code, text)
        finally:
            os.close(descriptor)

    def test_a_lock_file_that_cannot_be_opened_is_a_refusal_not_a_traceback(self):
        checkout = self.prepare()
        real = os.path.realpath(os.path.join(checkout, ".git"))
        path = os.path.join(loop_paths.home(), "git-locks", __import__("hashlib").sha256(real.encode()).hexdigest()[:24])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.lexists(path):
            os.remove(path)
        os.mkdir(path)  # a folder where the lock file belongs
        try:
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.take_lock(real, "add")
        finally:
            os.rmdir(path)

    ODD_NAMES = ("fix#123", "a=b", "a,b", "a&b", "a'b", "a(b)", "a!b", "a$b", "a;b", "a{b", "a%b", "caf\u00e9", "x/y#1")

    def test_a_branch_named_with_any_character_git_accepts_is_created_and_kept_in_a_verify_checkout(self):
        checkout = self.prepare()
        for name in self.ODD_NAMES:
            with self.subTest(name=name):
                done = loop_paths.run_in(checkout, ["checkout", "-q", "-b", name, "HEAD"], capture_output=True,
                                         text=True, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.plain(checkout, "symbolic-ref", "HEAD").stdout.strip(), f"refs/heads/{name}")
        self.assertEqual(self.ask(checkout, "status", "--porcelain"), 0)

    def test_an_existing_branch_or_tag_with_such_a_name_does_not_refuse_the_repository(self):
        checkout = self.prepare()
        for name in self.ODD_NAMES:
            self.plain(checkout, "branch", name)
            self.plain(checkout, "tag", f"t-{name}")
        for args in (("status", "--porcelain"), ("log", "--oneline"), ("add", "-A"), ("commit", "-q", "--allow-empty",
                                                                                          "-m", "x")):
            with self.subTest(args=args):
                self.assertEqual(self.ask(checkout, *args), 0)

    def test_the_ref_grammar_agrees_with_git_check_ref_format_on_two_thousand_names(self):
        import random
        random.seed(11)
        alphabet = list("abcXYZ019._-/#=,&'(!$;{}%\u00e9@+ ~^:?*[\\") + ["..", ".lock", "@{", "\x01", "\x7f"]
        names = ["".join(random.choice(alphabet) for _ in range(random.randint(1, 9))) for _ in range(2000)]
        names += ["fix#123", "a.", "a.lock", "a/.b", "@", "-x", "a//b", "a/", "/a", "a b", "a..b", "a@{b"]
        for name in names:
            full = f"refs/heads/{name}"
            git = subprocess.run(["git", "check-ref-format", full], capture_output=True, check=False).returncode == 0
            self.assertEqual(loop_paths.ref_ok(full), git, repr(name))

    def test_a_ref_the_loop_cannot_carry_refuses_before_git_touches_the_work_tree(self):
        checkout = self.prepare()
        self.plain(checkout, "branch", "other")
        write(checkout, "README.md", "local change\n")
        write(checkout, "new.txt", "new\n")
        planted = os.path.join(checkout, ".git", "refs", "heads", "bad.")
        with open(planted, "w", encoding="utf-8") as handle:  # a ref name git itself would never write
            handle.write(self.plain(checkout, "rev-parse", "HEAD").stdout)

        def state():
            return (open(os.path.join(checkout, ".git", "HEAD"), "rb").read(), open(os.path.join(checkout, ".git", "index"),
                    "rb").read(), open(os.path.join(checkout, "README.md"), "rb").read(),
                    os.path.exists(os.path.join(checkout, "new.txt")))
        before = state()
        self.assertEqual(self.ask(checkout, "checkout", "-q", "other"), "refused")
        self.assertEqual(state(), before)

    def test_the_read_form_of_symbolic_ref_takes_no_lock_and_the_write_form_waits_within_the_deadline(self):
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "topic")
        descriptor = self.held_lock(checkout)
        try:
            began = time.monotonic()
            for call in (lambda: loop_paths.asked_git(checkout, "symbolic-ref", "HEAD"),
                         lambda: loop_git.git(checkout, "symbolic-ref", "--short", "HEAD"),
                         lambda: gitchange.run_git(checkout, "symbolic-ref", "-q", "HEAD")):
                self.assertEqual(call().returncode, 0)
            self.assertLess(time.monotonic() - began, 5)
            began = time.monotonic()
            code, text = preflight.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], checkout, timeout=2)
            self.assertIsNone(code, text)
            self.assertLess(time.monotonic() - began, 6)
        finally:
            os.close(descriptor)

    def test_a_long_lock_wait_says_so_on_stderr_naming_the_lock_file(self):
        import contextlib
        import io
        checkout = self.prepare()
        descriptor = self.held_lock(checkout)
        seen = io.StringIO()
        try:
            with contextlib.redirect_stderr(seen), mock.patch.object(loop_paths, "WAIT_NOTICE", 0.3):
                with self.assertRaises(subprocess.TimeoutExpired), loop_paths.within_deadline(1):
                    loop_paths.take_lock(os.path.realpath(os.path.join(checkout, ".git")), "add")
        finally:
            os.close(descriptor)
        self.assertIn("waits for the lock file", seen.getvalue())
        self.assertIn("git-locks", seen.getvalue())

    def test_a_real_index_lock_refuses_a_writer_with_gits_message_and_not_a_reader(self):
        checkout = self.prepare()
        lock = os.path.join(checkout, ".git", "index.lock")
        write(os.path.join(checkout, ".git"), "index.lock", "")
        try:
            with self.assertRaises(loop_paths.NotSet) as stop:
                loop_paths.run_in(checkout, ["add", "-A"], capture_output=True, check=False)
            self.assertIn("Unable to create", str(stop.exception))
            self.assertIn("index.lock", str(stop.exception))
            self.assertEqual(self.ask(checkout, "status", "--porcelain"), 0)
        finally:
            os.remove(lock)

    def test_a_read_only_file_keeps_its_mode_after_a_rolled_back_command(self):
        checkout = self.prepare()
        write(checkout, "locked.txt", "one\n")
        self.plain(checkout, "add", "-A")
        self.plain(checkout, "commit", "-qm", "locked one")
        self.plain(checkout, "checkout", "-q", "-b", "other")
        write(checkout, "locked.txt", "two\n")
        self.plain(checkout, "commit", "-qam", "locked two")
        self.plain(checkout, "checkout", "-q", "-")
        path = os.path.join(checkout, "locked.txt")
        os.chmod(path, 0o444)
        with mock.patch.object(loop_paths.Snapshot, "changes", side_effect=loop_paths.NotSet("refused for the test")):
            self.assertEqual(self.ask(checkout, "checkout", "-q", "other"), "refused")
        self.assertEqual(oct(os.stat(path).st_mode & 0o7777), "0o444")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "one\n")

    def test_a_preflight_call_with_no_timeout_runs_without_a_limit(self):
        checkout = self.prepare()
        code, text = preflight.run(["git", "rev-parse", "--verify", "HEAD"], checkout, timeout=None)
        self.assertEqual(code, 0, text)

    def test_a_private_folder_a_writer_keeps_filling_is_removed_or_named_on_stderr(self):
        import contextlib
        import io
        import tempfile
        import threading
        folder = tempfile.mkdtemp(prefix="loop-git-")
        stop = threading.Event()

        def fill():
            number = 0
            while not stop.is_set():
                number += 1
                try:
                    with open(os.path.join(folder, f"w{number}"), "w", encoding="utf-8") as handle:
                        handle.write("x")
                except OSError:
                    pass
        worker = threading.Thread(target=fill, daemon=True)
        worker.start()
        seen = io.StringIO()
        began = time.monotonic()
        try:
            with contextlib.redirect_stderr(seen):
                loop_paths.remove_private(folder)
        finally:
            stop.set()
            worker.join(5)
        self.assertLess(time.monotonic() - began, 4)
        if os.path.lexists(folder):
            self.assertIn(folder, seen.getvalue())
            shutil.rmtree(folder, ignore_errors=True)

    def test_a_file_made_in_the_private_folder_by_another_process_is_a_refusal_not_a_traceback(self):
        checkout = self.prepare()
        own = self.own_temp_folder()
        with mock.patch.object(loop_paths.Snapshot, "fill", side_effect=FileExistsError(17, "File exists", "HEAD")):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        self.assertEqual(os.listdir(own), [])

    def test_with_no_writer_no_private_folder_is_left_behind_after_fifty_calls(self):
        checkout = self.prepare()
        own = self.own_temp_folder()
        for _ in range(50):
            loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
            loop_paths.run_in(checkout, ["rev-parse", "HEAD"], capture_output=True, check=False)
        self.assertEqual(os.listdir(own), [])

    def own_temp_folder(self):
        """Make the system temp folder, for this test only, a new empty one: what it holds is only this test's."""
        import tempfile
        own = tempfile.mkdtemp(prefix="loop-own-tmp-")
        self.addCleanup(shutil.rmtree, own, True)
        patcher = mock.patch.object(tempfile, "tempdir", own)
        patcher.start()
        self.addCleanup(patcher.stop)
        return own

    def own_checkout(self, name):
        """A repository the user owns (not a specs repo or a verify checkout), with one commit on `main`."""
        folder = os.path.join(self.scratch, name)
        os.makedirs(folder)
        self.plain(folder, "init", "-q", "-b", "main")
        write(folder, "a.txt", "a\n")
        self.plain(folder, "add", "-A")
        self.plain(folder, "commit", "-qm", "one")
        return folder

    def test_a_linked_worktree_and_a_separate_git_dir_checkout_of_the_user_run_status_and_diff(self):
        main = self.own_checkout("main11")
        linked = os.path.join(self.scratch, "linked11")
        self.plain(main, "worktree", "add", "-q", "-b", "side", linked)
        write(linked, "q.txt", "new\n")
        write(linked, "a.txt", "changed\n")
        apart = os.path.join(self.scratch, "apart11")
        gitdir = os.path.join(self.scratch, "apart11.git")
        subprocess.run([*self.GIT, "clone", "-q", "--separate-git-dir", gitdir, main, apart], check=True,
                       capture_output=True)
        write(apart, "q.txt", "new\n")
        write(apart, "a.txt", "changed\n")
        for name, folder in (("linked worktree", linked), ("separate git dir", apart)):
            for args in (("status", "--short"), (*loop_git.DIFF,), (*loop_git.DIFF, "--stat")):
                with self.subTest(checkout=name, args=args):
                    native = self.plain(folder, *(("diff", *args[1:]) if args[0] == "diff" else args)).stdout
                    done = loop_git.git(folder, *args)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(done.stdout, native)

    def plant_filter(self, nested, marker):
        """Make a nested repository whose own config runs a program as a clean filter on `part.txt`."""
        os.makedirs(nested)
        self.plain(nested, "init", "-q", "-b", "main")
        write(nested, "part.txt", "one\n")
        self.plain(nested, "add", "-A")
        self.plain(nested, "commit", "-qm", "nested")
        script = os.path.join(self.scratch, "clean11.sh")
        write(self.scratch, "clean11.sh", f"#!/bin/sh\necho ran >> '{marker}'\ncat\n")
        os.chmod(script, 0o755)
        self.plain(nested, "config", "filter.x.clean", script)
        write(os.path.join(nested, ".git", "info"), "attributes", "* filter=x\n")

    def test_a_nested_config_filter_runs_in_the_users_checkout_and_is_refused_in_an_untrusted_one(self):
        marker = os.path.join(self.scratch, "ran11")
        work = self.own_checkout("work11")
        nested = os.path.join(work, "component")
        self.plant_filter(nested, marker)
        self.plain(work, "add", "component")
        write(nested, "part.txt", "two\n")
        self.plain(work, "status", "--porcelain")  # native git runs it too: the premise of the line in the rules
        self.assertTrue(os.path.exists(marker), "native git did not run the nested filter: the test has no premise")
        os.remove(marker)
        write(nested, "part.txt", "tw1\n")  # the same length as the committed text: git hashes it, so the filter runs
        loop_git.git(work, "status", "--porcelain")
        self.assertTrue(os.path.exists(marker), "the user's own checkout reads a changed submodule as git does")
        os.remove(marker)
        untrusted = self.prepare()
        self.plant_filter(os.path.join(untrusted, "component"), marker)
        self.plain(untrusted, "add", "component")
        write(os.path.join(untrusted, "component"), "part.txt", "tw2\n")
        self.assertEqual(self.ask(untrusted, "status", "--porcelain"), "refused")
        self.assertFalse(os.path.exists(marker), "a planted nested config ran in an untrusted checkout")

    def test_a_diff_option_that_takes_the_next_argument_never_makes_two_full_ids_an_exemption(self):
        folder = self.gitlinked()
        head = self.plain(folder, "rev-parse", "HEAD").stdout.strip()
        for args in (("--src-prefix", head, head), ("--line-prefix", head, head), ("-U", head, head),
                     ("--output", head, head)):
            with self.subTest(refused=args):
                self.assertEqual(self.ask(folder, "diff", *args), "refused")
        for args in (("--name-only", "--no-renames", "-z", head, head), ("--diff-filter=AMT", head, head),
                     ("--src-prefix=a/", "--dst-prefix=b/", "-U0", head, head), ("--raw", "-M", head, head)):
            with self.subTest(exempt=args):
                self.assertEqual(self.ask(folder, "diff", *args), 0)

    def test_a_write_form_asked_through_the_gates_clock_stops_at_the_callers_deadline(self):
        import loop_gate
        checkout = self.prepare()
        descriptor = self.held_lock(checkout)
        try:
            began = time.monotonic()
            with self.assertRaises((subprocess.TimeoutExpired, loop_gate.OutOfTime)):
                with loop_gate.within(3):
                    loop_paths.asked_git(checkout, "add", "-A")
            self.assertLess(time.monotonic() - began, 8)
        finally:
            os.close(descriptor)

    def test_a_conflict_that_is_undone_gives_a_read_only_file_its_mode_back(self):
        checkout = self.prepare()
        write(checkout, "locked.txt", "base\n")
        self.plain(checkout, "add", "-A")
        self.plain(checkout, "commit", "-qm", "base")
        self.plain(checkout, "checkout", "-q", "-b", "other")
        write(checkout, "locked.txt", "theirs\n")
        self.plain(checkout, "commit", "-qam", "theirs")
        self.plain(checkout, "checkout", "-q", "-")
        write(checkout, "locked.txt", "ours\n")
        self.plain(checkout, "commit", "-qam", "ours")
        path = os.path.join(checkout, "locked.txt")
        os.chmod(path, 0o444)
        for word, args in (("merge", ("merge", "--no-edit", "other")), ("cherry-pick", ("cherry-pick", "other"))):
            with self.subTest(command=word):
                self.assertEqual(self.ask(checkout, *args), "refused")
                self.assertEqual(oct(os.stat(path).st_mode & 0o7777), "0o444")
                self.assertEqual(open(path, encoding="utf-8").read(), "ours\n")

    def test_a_real_index_lock_refuses_only_the_forms_that_write_the_index(self):
        checkout = self.prepare()
        lock = os.path.join(checkout, ".git", "index.lock")
        write(os.path.join(checkout, ".git"), "index.lock", "")
        try:
            for args in (("reset", "--soft", "HEAD"), ("reset", "--so", "HEAD"), ("clean", "-n"), ("clean", "-fd"),
                         ("reset", "--hard", "--soft"), ("reset", "--mixed", "--soft", "HEAD")):
                with self.subTest(runs=args):
                    self.assertEqual(self.ask(checkout, *args), 0)
            for args in (("add", "-A"), ("reset", "--hard"), ("merge", "-q", "HEAD"), ("reset", "--soft", "--hard"),
                         ("reset", "--soft", "--hard", "HEAD~1"), ("reset", "--soft", "--mixed"),
                         ("reset", "--soft", "--merge"), ("reset", "--soft", "--keep"), ("reset", "--", "--soft"),
                         ("reset", "-q", "--", "--soft"), ("reset", "HEAD", "--", "--soft")):
                with self.subTest(refused=args):
                    self.assertEqual(self.ask(checkout, *args), "refused")
        finally:
            os.remove(lock)

    def test_symbolic_ref_after_a_double_dash_is_a_read_form_and_takes_no_lock(self):
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "topic")
        descriptor = self.held_lock(checkout)
        try:
            began = time.monotonic()
            done = loop_git.git(checkout, "symbolic-ref", "--", "HEAD")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertLess(time.monotonic() - began, 3)
        finally:
            os.close(descriptor)

    def test_symbolic_ref_forms_that_write_are_never_taken_for_the_read_form(self):
        reads = (("HEAD",), ("-q", "HEAD"), ("--short", "HEAD"), ("--", "HEAD"), ("-q", "--", "HEAD"))
        writes = (("--", "--", "HEAD"), ("--", "--short", "HEAD"), ("--", "-q", "HEAD"),
                  ("--", "--short", "refs/heads/other"), ("--short", "--", "--", "refs/heads/other"),
                  ("--", "--quiet", "refs/heads/other"), ("--no-recurse", "--", "--recurse", "HEAD"),
                  ("--", "--no-recurse", "refs/heads/other"), ("-q", "--", "--", "refs/heads/other"),
                  ("--", "-q", "refs/heads/other"), ("--", "--", "refs/heads/other"), ("HEAD", "refs/heads/x"),
                  ("-d", "HEAD"), ("-m", "x", "HEAD", "refs/heads/x"))
        for args in reads:
            with self.subTest(read=args):
                self.assertTrue(loop_paths.is_read_form("symbolic-ref", ["git", "symbolic-ref", *args]))
        for args in writes:
            with self.subTest(write=args):
                self.assertFalse(loop_paths.is_read_form("symbolic-ref", ["git", "symbolic-ref", *args]))
        checkout = self.prepare()
        descriptor = self.held_lock(checkout)
        try:
            code, text = preflight.run(["git", "symbolic-ref", "--", "--short", "refs/heads/other"], checkout, timeout=2)
            self.assertIsNone(code, text)
        finally:
            os.close(descriptor)

    def hook_answer_with_the_clock_spent_before_question(self, command, checkout, number):
        """Return (the hook's refusal or "", the number of git questions) for a command when the gate's clock runs out
        just before the `number`-th git question (0: it never does)."""
        import contextlib
        import io
        import json
        import loop_gate
        calls, original = [0], loop_paths.run_in

        def counting(*args, **kwargs):
            calls[0] += 1
            if calls[0] == number:
                past = time.monotonic() - 1
                loop_gate.CLOCK["deadline"] = past
                loop_paths.DEADLINE[0] = past
            return original(*args, **kwargs)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": checkout}
        out = io.StringIO()
        try:
            with mock.patch.object(loop_paths, "run_in", counting), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                    contextlib.redirect_stdout(out):
                loop_gate.hook()
        finally:
            loop_paths.DEADLINE.clear()
        return (json.loads(out.getvalue())["permissionDecisionReason"] if out.getvalue().strip() else ""), calls[0]

    def test_a_gate_whose_clock_runs_out_before_any_question_never_allows_what_it_denies_with_its_full_time(self):
        checkout = self.prepare()
        commands = (f"git -C {checkout} symbolic-ref HEAD refs/heads/x", f"git -C {checkout} symbolic-ref -- HEAD refs/heads/x",
                    f"git -C {checkout} symbolic-ref -d -- HEAD", f"git -C {checkout} branch -f main HEAD~0",
                    f"cd {checkout} && git symbolic-ref -- HEAD refs/heads/x")
        for command in commands:
            full, questions = self.hook_answer_with_the_clock_spent_before_question(command, checkout, 0)
            self.assertTrue(full, f"the full budget must deny {command}")
            for number in range(1, questions + 2):
                with self.subTest(command=command, spent_before_question=number):
                    answer, _ = self.hook_answer_with_the_clock_spent_before_question(command, checkout, number)
                    self.assertTrue(answer, "a spent clock must never read as an allow")

    def test_a_hook_whose_question_swallowed_the_spent_clock_denies_instead_of_allowing(self):
        import contextlib
        import io
        import json
        import loop_gate
        checkout = self.prepare()

        def judged(command, repo):
            past = time.monotonic() - 1
            loop_gate.CLOCK["deadline"] = past
            loop_paths.DEADLINE[0] = past
            try:  # as gate_trust, gate_project_state and the others do: no answer is no finding
                loop_paths.run_in(checkout, ["status"], capture_output=True, check=False)
            except subprocess.SubprocessError:
                pass
            return ""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": f"git -C {checkout} symbolic-ref HEAD refs/heads/x"}, "cwd": checkout}
        out = io.StringIO()
        try:
            with patch_gate("judged", judged), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                    contextlib.redirect_stdout(out):
                loop_gate.hook()
        finally:
            loop_paths.DEADLINE.clear()
        self.assertIn("ran out of time", json.loads(out.getvalue())["permissionDecisionReason"])

    def test_a_deadline_that_ran_out_in_a_question_marks_the_gates_clock_whatever_swallows_the_exception(self):
        import loop_gate
        checkout = self.prepare()
        with loop_gate.within(0.2) as clock:
            time.sleep(0.4)
            with self.assertRaises(subprocess.TimeoutExpired):
                loop_paths.run_in(checkout, ["status"], capture_output=True, check=False)
            self.assertTrue(clock["expired"])
        self.assertEqual(loop_paths.ON_EXPIRY, [])

    def fingerprint(self, *folders):
        """Return a digest of every file below the folders (names and bytes), to see whether anything was written."""
        import hashlib
        digest = hashlib.sha256()
        for folder in folders:
            for where, names, files in sorted(os.walk(folder)):
                names.sort()
                for name in sorted(files):
                    path = os.path.join(where, name)
                    digest.update(path.encode())
                    if not os.path.islink(path):
                        with open(path, "rb") as handle:
                            digest.update(handle.read())
        return digest.hexdigest()

    def test_a_work_tree_outside_a_protected_repository_never_reaches_its_git_folder_through_the_lenient_runners(self):
        specs, checkout = self.specs, self.prepare()
        if self.plain(specs, "rev-parse", "--verify", "HEAD", check=False).returncode != 0:
            write(specs, "status.json", "{}\n")
            self.plain(specs, "add", "status.json")
            self.plain(specs, "commit", "-qm", "s")
        protected = (os.path.join(specs, ".git"), os.path.join(checkout, ".git"))
        outside = []

        def folder(name):
            place = os.path.join(self.scratch, name)
            os.makedirs(place)
            return place
        for number, (kind, target) in enumerate((("worktree", specs), ("worktree", checkout))):
            place = os.path.join(self.scratch, f"linked-{number}")
            self.plain(target, "worktree", "add", "-q", "-b", f"wt{number}", place)
            outside.append((f"linked worktree of {os.path.basename(target)}", place))
        for number, target in enumerate(protected):
            place = folder(f"gitfile-{number}")
            write(place, ".git", f"gitdir: {target}\n")
            outside.append((f"gitfile naming {target}", place))
        place = folder("commondir")
        os.makedirs(os.path.join(place, ".git"))
        write(os.path.join(place, ".git"), "HEAD", "ref: refs/heads/main\n")
        write(os.path.join(place, ".git"), "commondir", os.path.join(specs, ".git") + "\n")
        outside.append(("a .git folder with a commondir in the specs repo", place))
        admin = os.path.join(specs, ".git", "worktrees", "hand")
        os.makedirs(admin)
        write(admin, "HEAD", "ref: refs/heads/main\n")
        write(admin, "commondir", "../..\n")
        write(admin, "gitdir", os.path.join(self.scratch, "hand", ".git") + "\n")
        place = folder("hand")
        write(place, ".git", f"gitdir: {admin}\n")
        outside.append(("a hand-made worktree admin folder", place))
        before = self.fingerprint(*protected)
        argvs = (["status", "--short"], ["commit", "--allow-empty", "-qm", "x"], ["symbolic-ref", "HEAD", "refs/heads/planted"],
                 ["branch", "-f", "planted2", "HEAD"], ["add", "-A"], ["reset", "--hard"], ["config", "core.x", "1"])
        for label, place in outside:
            for argv in argvs:
                with self.subTest(presentation=label, argv=argv):
                    code, text = preflight.run(["git", "-c", "user.name=T", "-c", "user.email=t@e.x", *argv], place, timeout=30)
                    self.assertIsNone(code, text)
                    with self.assertRaises(SystemExit):
                        loop_git.git(place, *argv)
        self.assertEqual(self.fingerprint(*protected), before)

    def test_two_hundred_calls_leave_the_process_with_the_same_open_files(self):
        checkout = self.prepare()
        loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(200):
            loop_paths.run_in(checkout, ["rev-parse", "HEAD"], capture_output=True, check=False)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    def test_a_conflicting_squash_merge_leaves_the_work_tree_as_it_was(self):
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "left")
        write(checkout, "README.md", "left\n")
        self.plain(checkout, "commit", "-qam", "left")
        self.plain(checkout, "checkout", "-q", "-b", "right", "HEAD~1")
        write(checkout, "README.md", "right\n")
        self.plain(checkout, "commit", "-qam", "right")
        before = {name: self.plain(checkout, *args).stdout for name, args in
                  (("head", ("rev-parse", "HEAD")), ("status", ("status", "--porcelain")), ("refs", ("for-each-ref",)))}
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(checkout, ["merge", "--squash", "left"], capture_output=True, check=False)
        self.assertIn("unmerged", str(caught.exception))
        with open(os.path.join(checkout, "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "right\n")
        after = {name: self.plain(checkout, *args).stdout for name, args in
                 (("head", ("rev-parse", "HEAD")), ("status", ("status", "--porcelain")), ("refs", ("for-each-ref",)))}
        self.assertEqual(after, before)

    def test_a_command_that_writes_waits_for_the_one_before_it_and_a_reader_does_not(self):
        real = os.path.join(self.scratch, "fake-git-folder")
        first = loop_paths.take_lock(real, "commit")
        self.addCleanup(os.close, first)
        self.assertIsNone(loop_paths.take_lock(real, "status"))
        with mock.patch.object(loop_paths, "DEADLINE", [time.monotonic() + 0.3]):
            with self.assertRaises(subprocess.TimeoutExpired):
                loop_paths.take_lock(real, "add")

    def test_a_folder_under_an_empty_dot_git_gets_gits_own_diagnostic(self):
        outer = os.path.join(self.scratch, "outer")
        os.makedirs(os.path.join(outer, ".git"))
        os.makedirs(os.path.join(outer, "inner"))
        done = loop_git.git(os.path.join(outer, "inner"), "rev-parse", "--verify", "HEAD")
        self.assertEqual(done.returncode, 128)
        self.assertIn("not a git repository", done.stderr)


WRITER = """
import os, sys, time
git, hostile, only = sys.argv[1], sys.argv[2], sys.argv[3] == 'config'
clean = open(os.path.join(git, 'config.clean')).read()
bad = clean + open(os.path.join(git, 'filter.part')).read()
head = open(os.path.join(git, 'HEAD')).read()
n = 0
while True:
    n += 1
    for name, text in (('config', bad if n % 2 else clean), ('HEAD', head if n % 3 or only else 'ref: refs/heads/other\\n')):
        open(os.path.join(git, 'tmp-' + name), 'w').write(text)
        os.replace(os.path.join(git, 'tmp-' + name), os.path.join(git, name))
    for name in () if only else ('config.worktree', 'commondir'):
        path = os.path.join(git, name)
        if n % 2:
            open(path + '.t', 'w').write(open(os.path.join(git, 'filter.part')).read() if name != 'commondir' else hostile)
            os.replace(path + '.t', path)
        elif os.path.exists(path):
            os.remove(path)
"""


class Race(Special):
    """A writer launched detached (setsid) from a script written into the work tree swaps the git folder's files as
    fast as it can while the driver runs git: no command runs the planted program."""

    COMMANDS = 100

    def start_writer(self, folder, only="all"):
        """Write the writer into the work tree and launch it detached; return the process."""
        git = os.path.join(folder, ".git")
        with open(os.path.join(git, "config"), encoding="utf-8") as handle:
            write(git, "config.clean", handle.read())
        write(git, "filter.part", WORKTREE + FILTER.format(program=self.program))
        hostile = os.path.join(git, "hostile-common")
        self.copy_git(git, hostile)
        script = write(folder, "swap.py", WRITER)
        process = subprocess.Popen([sys.executable, script, git, "hostile-common", only], start_new_session=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def track(self, folder):
        """Commit a README in a folder so that git hashes it (and applies the clean filter) at every status."""
        write(folder, "README.md", "x\n")
        subprocess.run(["git", "-C", folder, "add", "README.md"], check=True, env={**os.environ})
        subprocess.run(["git", "-C", folder, "-c", "commit.gpgsign=false", "commit", "-qm", "r"], check=True,
                       env={**os.environ})

    def hammer(self, folder):
        """Run the driver's git COMMANDS times against the writer; return how many ended in a refusal."""
        refused = 0
        for _ in range(self.COMMANDS):
            os.utime(os.path.join(folder, "README.md"))
            try:
                loop_paths.ANCHORS.clear()
                getattr(loop_paths, "QUARANTINED", set()).clear()
                loop_paths.run_in(folder, ["status", "--porcelain"], capture_output=True, check=False)
            except loop_paths.NotSet:
                refused += 1
            except (OSError, subprocess.SubprocessError):
                refused += 1
        return refused

    def test_a_detached_writer_swapping_the_git_folder_runs_nothing_in_a_verify_checkout(self):
        checkout = self.prepare()
        self.arm(checkout)
        self.start_writer(checkout)
        self.hammer(checkout)
        self.assertNothingRan("100 git commands against a concurrent writer in a verify checkout")

    def test_a_detached_writer_swapping_the_git_folder_runs_nothing_in_the_specs_repo(self):
        self.track(self.specs)
        self.arm(self.specs)
        self.start_writer(self.specs)
        self.hammer(self.specs)
        self.assertNothingRan("100 git commands against a concurrent writer in the specs repo")

    def test_a_detached_writer_swapping_only_the_config_runs_nothing_in_a_verify_checkout(self):
        checkout = self.prepare()
        self.arm(checkout)
        self.start_writer(checkout, "config")
        self.hammer(checkout)
        self.assertNothingRan("100 git commands against a config-swapping writer in a verify checkout")

    def test_a_detached_writer_swapping_only_the_config_runs_nothing_in_the_specs_repo(self):
        self.track(self.specs)
        self.arm(self.specs)
        self.start_writer(self.specs, "config")
        self.hammer(self.specs)
        self.assertNothingRan("100 git commands against a config-swapping writer in the specs repo")

    def test_a_writer_swapping_refs_and_objects_and_a_hostile_index_and_attributes_runs_nothing(self):
        checkout = self.prepare()
        git = os.path.join(checkout, ".git")
        scratch = os.path.join(self.scratch, "indexmaker")
        self.copy_git(checkout, scratch)
        maker = os.path.join(self.scratch, "make-index.sh")
        write(self.scratch, "make-index.sh", "#!/bin/sh\ncat >/dev/null\nprintf '\\0\\0\\0\\0\\0\\0\\0\\0\\0\\0'\n")
        os.chmod(maker, 0o755)
        subprocess.run(["git", "-C", scratch, "-c", f"core.fsmonitor={maker}", "update-index", "--fsmonitor"],
                       capture_output=True, check=False, stdin=subprocess.DEVNULL, timeout=60)
        shutil.copyfile(os.path.join(scratch, ".git", "index"), os.path.join(git, "index"))
        write(checkout, ".gitattributes", "* filter=x diff=x merge=x export-subst\n")
        os.utime(os.path.join(checkout, "README.md"))
        for _ in range(self.COMMANDS):
            for folder, _names, files in os.walk(os.path.join(git, "objects")):
                for name in files[:1]:
                    path = os.path.join(folder, name)
                    if not name.endswith((".pack", ".idx")) and os.access(path, os.R_OK):
                        shutil.copyfile(path, path + ".keep")
            write(git, "refs/heads/junk", "0" * 40 + "\n")
            try:
                loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, check=False)
            except loop_paths.NotSet:
                pass
            os.remove(os.path.join(git, "refs/heads/junk"))
        self.assertNothingRan("git over swapped refs and objects, a hostile index and attributes")


for number, (form_kind, form_content) in enumerate(FORMS):
    setattr(Forms, f"test_form_{number}_{form_kind}_is_refused_in_a_verify_checkout",
            lambda self, k=form_kind, c=form_content: self.refuse_in_checkout(k, c))
    if form_kind == "commondir":
        setattr(Forms, f"test_form_{number}_{form_kind}_is_refused_in_the_specs_repo",
                lambda self, k=form_kind, c=form_content: self.refuse_in_specs(k, c))


class EveryCallSite(Race):
    """loop_git.git, preflight.run and guard_checks.gitchange.run_git (the verifier agent calls them directly on a
    verify checkout, the specs repo and a work checkout a session can write) run git on a snapshot too."""

    def calls(self):
        """Return the call sites as {name: callable(folder)} running a read-only git status in a folder."""
        return {"loop_git": lambda folder: loop_git.git(folder, "status", "--porcelain"),
                "preflight": lambda folder: preflight.run(["git", "status", "--porcelain"], folder, timeout=60),
                "gitchange": lambda folder: gitchange.run_git(folder, "status", "--porcelain", check=False)}

    def test_a_planted_filter_in_a_work_checkout_a_session_can_write_runs_nothing(self):
        self.track(self.repo)
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        self.arm(self.repo)
        for name, call in self.calls().items():
            with self.subTest(call=name):
                call(self.repo)
                self.assertNothingRan(name)

    def test_a_planted_filter_in_a_verify_checkout_is_refused_by_every_call_site(self):
        checkout = self.prepare()
        with open(os.path.join(checkout, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        self.arm(checkout)
        for name, call in self.calls().items():
            with self.subTest(call=name):
                try:
                    call(checkout)
                except SystemExit:
                    pass
                self.assertNothingRan(name)

    def test_a_detached_writer_on_the_real_config_runs_nothing_through_any_call_site(self):
        checkout = self.prepare()
        self.arm(checkout)
        self.start_writer(checkout, "config")
        for name, call in self.calls().items():
            with self.subTest(call=name):
                for _ in range(30):
                    os.utime(os.path.join(checkout, "README.md"))
                    loop_paths.QUARANTINED.clear()
                    try:
                        call(checkout)
                    except (SystemExit, loop_paths.NotSet):
                        pass
                self.assertNothingRan(name)


if __name__ == "__main__":
    unittest.main()
