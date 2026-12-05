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
import unittest
from unittest import mock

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
        shutil.copytree(git, hostile, symlinks=True)
        with open(os.path.join(hostile, "config"), "a", encoding="utf-8") as handle:
            handle.write(WORKTREE + FILTER.format(program=self.program))
        if kind == "gitfile":
            os.rename(git, benign)
            write(folder, ".git", content)
        else:
            if not os.path.exists(benign):
                shutil.copytree(git, benign, symlinks=True)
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
        with self.assertRaises(loop_paths.NotSet) as caught:
            self.gitrun(checkout, *who, "merge", "left")
        self.assertIn("in progress", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(checkout, ".git", "MERGE_HEAD")))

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
        shutil.copytree(git, hostile, symlinks=True)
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
        shutil.copytree(checkout, scratch, symlinks=True)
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


if __name__ == "__main__":
    unittest.main()
