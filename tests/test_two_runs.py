"""Two feature runs at once: what one does to the specs repo and the files while the other reads or writes them.
On Linux a stand-in takes the other run's place at the exact moment; Windows only hits these now and then."""
import contextlib
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_md  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402


class SpecsGit(RepoCase):
    """The driver's git in the specs repo while a session of another feature commits there with plain git."""

    def setUp(self):
        super().setUp()
        self.specs = self.specs_repo()[0]
        named = mock.patch.dict(os.environ, {loop_paths.ENV_SPECS: self.specs})
        named.start()
        self.addCleanup(named.stop)

    def staged(self):
        return self.git("diff", "--cached", "--name-only", repo=self.specs).split()

    def test_an_add_waits_for_the_index_lock_another_commit_holds(self):
        write(self.specs, "status.json", "{}\n")
        lock = os.path.join(self.specs, ".git", "index.lock")
        write(os.path.dirname(lock), "index.lock", "")
        let_go = threading.Timer(0.3, os.remove, [lock])
        let_go.start()
        self.addCleanup(let_go.join)
        self.assertEqual(project_run.run_git_waiting(self.specs, "add", "--", "status.json"), (0, ""))
        self.assertEqual(self.staged(), ["status.json"])

    def test_an_add_whose_index_another_commit_changed_under_it_is_run_again(self):
        write(self.specs, "status.json", "{}\n")
        write(self.specs, "other.json", "{}\n")
        real, times = subprocess.run, []

        def beside(argv, *args, **kwargs):
            done = real(argv, *args, **kwargs)
            if "status.json" in argv and not times:
                times.append(1)
                self.git("add", "--", "other.json", repo=self.specs)  # the session, between the run and the sync back
            return done

        with mock.patch.object(loop_paths.subprocess, "run", beside):
            self.assertEqual(project_run.run_git_waiting(self.specs, "add", "--", "status.json"), (0, ""))
        self.assertEqual(self.staged(), ["other.json", "status.json"])  # neither one is lost

    def test_a_lock_that_stays_is_answered_as_git_answers_it(self):
        write(self.specs, ".git/index.lock", "")
        with mock.patch.object(loop_paths, "INDEX_LOCK_TRIES", 3):
            code, said = project_run.run_git_waiting(self.specs, "add", "--", "README.md")
        self.assertEqual(code, 128)
        self.assertIn("index.lock", said)


class Replace(unittest.TestCase):
    """write_atomic over a file another run has open: Windows refuses the rename until the reader closes it."""

    def write_with(self, denials, system="nt"):
        real, left = os.replace, [denials]

        def held(source, target):
            if left[0]:
                left[0] -= 1
                raise PermissionError(13, "Access is denied")
            return real(source, target)

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "line-report.session.json")
            with mock.patch.object(os, "replace", held), mock.patch.object(os, "name", system):
                try:
                    loop_md.write_atomic(path, "new\n")
                finally:
                    found = sorted(os.listdir(folder))
            return found

    def test_a_reader_that_lets_go_is_waited_out(self):
        self.assertEqual(self.write_with(2), ["line-report.session.json"])

    def test_a_denial_that_stays_and_one_off_windows_are_raised(self):
        for denials, system in ((10 ** 6, "nt"), (1, "posix")):
            with self.subTest(system=system), self.assertRaises(PermissionError):
                self.write_with(denials, system)


class ApprovalCheck(unittest.TestCase):
    """The check before a session reads the whole split folder, where the other run writes through temporary files."""

    def test_the_drivers_check_before_a_session_holds_the_project_lock(self):
        held, seen = [], []

        @contextlib.contextmanager
        def lock(ctx, status):
            held.append(1)
            try:
                yield
            finally:
                held.pop()

        def check(*args):
            seen.append(bool(held))
            raise project_run.Stopped("far enough", "nothing")

        ctx = {"sync": lock}
        with mock.patch.object(project_run, "open_item", return_value=({}, None)), \
                mock.patch.object(project_run, "own_result", return_value=None), \
                mock.patch.object(project_run, "attempt_check", return_value=(None, None)), \
                mock.patch.object(project_run, "check_item", check), self.assertRaises(project_run.Stopped):
            project_run.drive_item(ctx, {}, "count-lines", "prompt")
        self.assertEqual(seen, [True])


class CheckRun(unittest.TestCase):
    """A check that could not run says what it said."""

    def test_the_refusal_carries_the_checks_own_words(self):
        argv = [sys.executable, "-c", "import sys; print('cannot read .write-1.tmp', file=sys.stderr); sys.exit(2)"]
        with mock.patch.object(project_run, "check_folder", return_value="."), \
                self.assertRaises(project_run.Refused) as refused:
            project_run.check_run({}, argv, "check_backlog.py verify-approval", 60)
        self.assertIn("cannot read .write-1.tmp", str(refused.exception))


if __name__ == "__main__":
    unittest.main()
