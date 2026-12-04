"""Tests for the clean-up items D1 made to the driver's checks: what a check that could not run is read as."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import project_unpark  # noqa: E402
import check_tests_locked  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402


class GateCrash(RepoCase):
    """C3: a check that raises is 'could not check' (exit 2), which the driver reads as Refused, not 'refused' (1)."""

    def run_check(self, error):
        """Run `check merge` with the rules raising error; return (exit code, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(loop_gate, "check", side_effect=error), redirect_stdout(out), redirect_stderr(err):
            code = loop_gate.main(["check", "merge", "--repo", self.repo])
        return code, err.getvalue()

    def test_an_unexpected_exception_exits_2_and_says_what_it_was(self):
        for error in (loop_paths.NotSet("cannot read item.json"), ValueError("bad"), OSError("disk"),
                      KeyError("task")):
            with self.subTest(error=type(error).__name__):
                code, message = self.run_check(error)
                self.assertEqual(code, 2)
                self.assertIn(type(error).__name__, message)

    def test_a_check_that_cannot_be_made_still_exits_2(self):
        self.assertEqual(self.run_check(loop_gate.CannotCheck("no git"))[0], 2)

    def test_a_system_exit_is_not_swallowed(self):
        with self.assertRaises(SystemExit):
            self.run_check(SystemExit(3))


class LockCheckExit(RepoCase):
    """C4: check_tests_locked's helpers end with stop(), a SystemExit; the driver turns it into Refused."""

    def test_a_stop_inside_the_project_lock_check_is_a_refusal_not_an_exit(self):
        with mock.patch.object(check_tests_locked, "project_lock_problems", side_effect=SystemExit(2)):
            with self.assertRaises(project_run.Refused) as caught:
                project_run.lock_refusal({"production": self.repo}, os.path.join(self.repo, "001-a"), "HEAD")
        self.assertIn("could not be checked", str(caught.exception))

    def test_a_malformed_earlier_item_json_is_a_refusal_not_a_traceback(self):
        """C1 made the driver read every earlier folder's item.json, as the gate does; a bad one raises NotSet."""
        with mock.patch.object(check_tests_locked, "project_lock_problems",
                               side_effect=loop_paths.NotSet("item.json must hold exactly item, base and approval")):
            with self.assertRaisesRegex(project_run.Refused, "could not be checked: .*item.json must hold"):
                project_run.lock_refusal({"production": self.repo}, os.path.join(self.repo, "001-a"), "HEAD")


class CommittedLockRead(RepoCase):
    """C5: a git that fails is not 'no committed lock'; a missing lock, or a repo with no commit, still is."""

    def failing(self, word):
        """Return a subprocess.run that fails the git command carrying word and runs every other for real."""
        real = subprocess.run

        def run(argv, *args, **kwargs):
            if word in argv:
                return subprocess.CompletedProcess(argv, 128, b"", b"fatal: simulated")
            return real(argv, *args, **kwargs)
        return run

    def test_a_committed_lock_is_read_and_a_missing_one_is_none(self):
        write(os.path.join(self.repo, "001-a"), "tests-lock.json", "{}")
        self.commit("lock")
        self.assertEqual(check_tests_locked.committed_lock_bytes(self.repo, "001-a"), b"{}")
        self.assertIsNone(check_tests_locked.committed_lock_bytes(self.repo, "002-b"))

    def test_a_git_that_fails_raises_instead_of_reading_as_none(self):
        write(os.path.join(self.repo, "001-a"), "tests-lock.json", "{}")
        self.commit("lock")
        for word in ("ls-tree", "show"):
            with self.subTest(word), mock.patch.object(subprocess, "run", self.failing(word)):
                with self.assertRaises(check_tests_locked.GitFailed):
                    check_tests_locked.committed_lock_bytes(self.repo, "001-a")

    def test_the_callers_do_not_read_a_failure_as_no_lock(self):
        spec = os.path.join(self.repo, "001-a")
        write(spec, "tests-lock.json", "{}")
        self.commit("lock")
        with mock.patch.object(subprocess, "run", self.failing("ls-tree")):
            self.assertIsNone(project_unpark.lock_digest(spec))
            with self.assertRaises(check_tests_locked.UnreadableLock):
                check_tests_locked.committed_lock(self.repo, "001-a", strict=True)
            found = project_run.tests_lock_park({}, "W001", {}, spec, "a", "b")
        self.assertIn("git could not read its committed tests lock", found)


class BestEffortLabels(unittest.TestCase):
    """C12: two checks that guess or do nothing on some systems say so where they are written."""

    def test_a_live_pid_with_an_unknown_start_time_is_taken_for_the_recorded_process(self):
        with mock.patch.object(project_trust, "start_time", return_value=None):
            self.assertTrue(project_trust.same_process(1, "123", lambda _: True))
            self.assertTrue(project_trust.same_process(1, None, lambda _: True))
            self.assertFalse(project_trust.same_process(1, "123", lambda _: False))

    def test_the_orphan_sweep_does_nothing_off_linux(self):
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertFalse(project_trust.adopt_orphans())

    def test_both_docstrings_say_best_effort(self):
        for function in (project_trust.same_process, project_trust.adopt_orphans):
            self.assertIn("Best-effort", function.__doc__, function.__name__)


class PinUnreadable(unittest.TestCase):
    """C13: a plugin file that cannot be read when the plugin is pinned is a refusal, not a traceback."""

    def test_start_and_accept_refuse(self):
        broken = mock.patch.object(project_trust, "plugin_hashes", side_effect=PermissionError("denied"))
        with broken, self.assertRaisesRegex(project_run.Refused, "cannot be read to pin them: denied"):
            project_run.open_project({"status": "none"}, [])
        with tempfile.TemporaryDirectory() as folder:
            status = os.path.join(folder, "status.json")
            with open(status, "w", encoding="utf-8") as handle:
                handle.write("{}")
            args = mock.Mock()
            with broken, mock.patch.object(project_run, "person_check"), \
                    mock.patch.object(project_run, "context", return_value={"status": status}), \
                    mock.patch.object(project_run, "take_lock"), mock.patch.object(project_run, "drop_lock"), \
                    self.assertRaisesRegex(project_run.Refused, "cannot be read to pin them: denied"):
                project_run.accept(args)


class ItemFieldsNoNewline(unittest.TestCase):
    """C15: item.json fields are matched whole: a trailing newline is not part of an item, a branch or a hash."""

    GOOD = {"item": "W001", "base": "project/demo", "approval": "a" * 64}

    def test_a_field_with_a_trailing_newline_is_refused(self):
        self.assertEqual(loop_paths.parse_item(json.dumps(self.GOOD), "item.json"), self.GOOD)
        for field in self.GOOD:
            with self.subTest(field), self.assertRaises(loop_paths.NotSet):
                loop_paths.parse_item(json.dumps({**self.GOOD, field: self.GOOD[field] + "\n"}), "item.json")

    def test_the_slug_and_the_names_have_no_trailing_newline_either(self):
        for pattern, value in ((loop_paths.SLUG, "demo"), (loop_paths.ITEM_ID, "R2"),
                               (loop_paths.PROJECT_BRANCH, "project/x"), (loop_paths.APPROVAL, "0" * 64)):
            self.assertTrue(pattern.match(value))
            self.assertFalse(pattern.match(value + "\n"), pattern.pattern)


if __name__ == "__main__":
    unittest.main()
