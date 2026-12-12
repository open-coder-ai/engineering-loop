"""W3-39: the loop's diff of a project repo runs no program its config names; plus three hygiene fixes beside it.

`select_checks.diff_text` reads `git diff` in a folder whose config the loop does not trust. Each hostile case plants a
program in a real repo (a marker file says it ran) and calls diff_text on it. The other cases: a revision that looks
like an option is only ever a revision (tracked_at), a stopped filters_off leaves no snapshot folder behind, and
loop_md.git counts the caller's loop_paths.DEADLINE (an injected deadline, no sleeping).
"""
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_md  # noqa: E402
import loop_md_git  # noqa: E402
import loop_paths  # noqa: E402
import select_checks  # noqa: E402
import select_checks_diff


@unittest.skipIf(os.name == "nt", "the planted programs are shell scripts")
class Hostile(RepoCase):
    """A project repo (no specs repo) whose config names a program; diff_text must not start it."""

    def setUp(self):
        """Commit a file, change it in the work tree (git must compare content), and make a marker-writing program."""
        super().setUp()
        write(self.repo, "f.txt", "one\n")
        write(self.repo, ".gitattributes", "*.txt filter=x diff=x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "files")
        write(self.repo, "f.txt", "two two\n")
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.tools = os.path.realpath(tools.name)
        self.marker = os.path.join(self.tools, "marker")
        self.program = self.make("runs.sh", f"touch '{self.marker}'\ncat\n")
        self.slow = self.make("slow.sh", f"touch '{self.marker}'\nsleep 30\n")
        # no global or system config in the way of what the test plants; the repo's own config is what is tested
        patch = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
        patch.start()
        self.addCleanup(patch.stop)

    def make(self, name, text):
        """Write an executable shell script in the tools folder and return its path."""
        path = write(self.tools, name, "#!/bin/sh\n" + text)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def diff(self, unread=None):
        """Run diff_text on the work tree against HEAD with a short deadline; return (text, unread)."""
        unread = [] if unread is None else unread
        with mock.patch.object(select_checks_diff, "DIFF_SECONDS", 5):
            return select_checks.diff_text(self.repo, "HEAD", None, unread), unread

    def assert_not_run(self, text, unread):
        """Assert the marker was never written, the diff was read whole and still shows the change."""
        self.assertFalse(os.path.exists(self.marker), "git ran the planted program")
        self.assertEqual(unread, [], "the diff was cut")
        self.assertIn("+two two", text)

    def test_a_clean_filter_is_not_run(self):
        self.git("config", "filter.x.clean", self.program)
        self.assert_not_run(*self.diff())

    def test_a_filter_process_does_not_hold_the_call(self):
        self.git("config", "filter.x.process", self.slow)
        started = time.monotonic()
        result = self.diff()
        self.assertLess(time.monotonic() - started, 4, "the call waited for the filter")
        self.assert_not_run(*result)

    def test_a_textconv_is_not_run(self):
        self.git("config", "diff.x.textconv", self.program)
        self.assert_not_run(*self.diff())

    def test_diff_external_is_not_run(self):
        self.git("config", "diff.external", self.program)
        self.assert_not_run(*self.diff())

    def test_an_fsmonitor_is_not_run(self):
        self.git("config", "core.fsmonitor", self.program)
        self.assert_not_run(*self.diff())

    def test_the_callers_programs_in_the_environment_are_not_passed(self):
        """GIT_EXTERNAL_DIFF and friends do not reach git; lazy fetch and transports stay off."""
        seen = []
        real = select_checks_diff.bounded_git

        def spy(argv, env=None):
            """Record the environment diff_text gives git, then run it."""
            seen.append(env)
            return real(argv, env)
        poisoned = {"GIT_EXTERNAL_DIFF": self.program, "GIT_ASKPASS": self.program, "GIT_NO_LAZY_FETCH": "0",
                    "GIT_ALLOW_PROTOCOL": "file:ext"}
        with mock.patch.dict(os.environ, poisoned), mock.patch.object(select_checks_diff, "bounded_git", spy):
            text, unread = self.diff()
        self.assert_not_run(text, unread)
        env = seen[0]
        self.assertFalse("GIT_EXTERNAL_DIFF" in env, "GIT_EXTERNAL_DIFF reached git")
        self.assertFalse("GIT_ASKPASS" in env, "GIT_ASKPASS reached git")
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")

    def test_the_argument_list_has_no_textconv_after_the_verb(self):
        seen = []
        with mock.patch.object(select_checks_diff, "bounded_git", lambda argv, env=None: (seen.append(argv), ("", None))[1]):
            select_checks.diff_text(self.repo, "HEAD", None, [])
        argv = seen[0]
        self.assertIn("--no-textconv", argv[argv.index("diff"):])


class OptionLikeRevision(RepoCase):
    """A revision that looks like an option is a revision after --end-of-options, never an option."""

    def test_a_branch_named_like_an_option_is_read_as_a_revision(self):
        self.git("update-ref", "refs/heads/-x", "HEAD")
        self.assertEqual(loop_md.tracked_at(self.repo, "-x"), {"README.md"})

    def test_an_option_given_as_a_revision_is_refused(self):
        for revision in ("--help", "--name-only"):
            with self.subTest(revision=revision), self.assertRaises(SystemExit) as caught:
                loop_md.tracked_at(self.repo, revision)
            self.assertEqual(caught.exception.code, 2)


class StoppedFiltersOff(RepoCase):
    """filters_off stops a read (an editor is a program); the snapshot the call made is not left behind."""

    def setUp(self):
        """Name a specs repo and a loop home in the environment."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs,
                                             "ENGINEERING_LOOP_HOME": os.path.realpath(home.name)})
        patch.start()
        self.addCleanup(patch.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)

    def folders(self):
        """Return the private git folders of the snapshots that exist on disk."""
        return {name for name in os.listdir(tempfile.gettempdir()) if name.startswith("loop-git-")}

    def test_no_snapshot_is_left_when_filters_off_stops(self):
        before_folders, before_entries = self.folders(), dict(loop_paths.SNAPSHOTS)
        for flag in ("-e", "--edit"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit):
                loop_md.read(self.specs, "config", flag)
        self.assertEqual(loop_paths.SNAPSHOTS, before_entries)
        self.assertEqual(self.folders() - before_folders, set())

    def test_a_later_read_still_works(self):
        with self.assertRaises(SystemExit):
            loop_md.read(self.specs, "config", "-e")
        self.assertEqual(loop_md.read(self.specs, "rev-parse", "--is-inside-work-tree").returncode, 0)


class Deadline(RepoCase):
    """loop_md.git counts loop_paths.DEADLINE: an injected deadline, with no waiting on the clock."""

    def setUp(self):
        """Leave the module's deadline list as it was."""
        super().setUp()
        self.addCleanup(loop_paths.DEADLINE.clear)
        loop_paths.DEADLINE.clear()

    def timers(self, deadline):
        """Run loop_md.git under an injected deadline and return the intervals of the timers it started."""
        intervals = []
        real = loop_md_git.threading.Timer

        def timer(interval, function):
            """Record the interval, return a real timer."""
            intervals.append(interval)
            return real(interval, function)
        loop_paths.DEADLINE.append(deadline)
        with mock.patch.object(loop_md_git.threading, "Timer", timer):
            names = loop_md.git(self.repo, "ls-files", "-z")
        return names, intervals

    def test_the_timer_is_cut_to_the_time_the_caller_has_left(self):
        names, intervals = self.timers(time.monotonic() + 30)
        self.assertEqual(names, ["README.md"])
        self.assertEqual(len(intervals), 1)
        self.assertLessEqual(intervals[0], 30)

    def test_no_deadline_leaves_the_timer_at_its_own_limit(self):
        intervals = []
        real = loop_md_git.threading.Timer
        with mock.patch.object(loop_md_git.threading, "Timer", lambda i, f: (intervals.append(i), real(i, f))[1]):
            loop_md.git(self.repo, "ls-files", "-z")
        self.assertEqual(intervals, [loop_md.GIT_SECONDS])

    def test_a_spent_deadline_stops_before_git_starts(self):
        started, real = [], loop_md_git.threading.Timer
        loop_paths.DEADLINE.append(time.monotonic() - 1)
        with mock.patch.object(loop_md_git.threading, "Timer", lambda *a: (started.append(a), real(*a))[1]), \
                self.assertRaises(SystemExit) as caught:
            loop_md.git(self.repo, "ls-files", "-z")
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(started, [], "git was started after the deadline")


if __name__ == "__main__":
    unittest.main()
