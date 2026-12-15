"""Tests for the driver's child processes: the specs variable, the path without os.waitid, and the Windows job."""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from helpers import MODELS, SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_run  # noqa: E402

LEFTOVER = ("import subprocess, sys\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "open(sys.argv[1], 'w').write(str(child.pid))\nprint('done')\n")


def pid_in(path):
    """Return the process id a test child wrote to the file."""
    with open(path, encoding="utf-8") as handle:
        return int(handle.read())


def gone(pid):
    """Wait up to ten seconds for a process to end; return whether it did."""
    for _ in range(100):
        if not project_run.alive(pid):
            return True
        time.sleep(0.1)
    return False


class SessionEnvironment(unittest.TestCase):
    """An item session is started with the specs repo named in ENGINEERING_LOOP_SPECS, whatever the driver had."""

    def test_the_session_gets_the_drivers_specs_repo_in_its_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen = os.path.join(tmp, "seen")
            script = os.path.join(tmp, "agent.py")
            with open(script, "w", encoding="utf-8") as handle:
                handle.write(f"import os\nopen({seen!r}, 'w').write(os.environ.get({loop_paths.ENV_SPECS!r}, '-'))\n")
            specs = os.path.join(tmp, "specs")
            ctx = {"agent": "claude", "commands": ["git status"], "production": tmp, "sessions_dir": tmp,
                   "specs": specs, "agent_command": f"{sys.executable} {script} __PROMPT__ __MODE__",
                   "status": os.path.join(tmp, "status.json"), "status_md": os.path.join(tmp, "status.md"),
                   "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                           "session_limits": {"turns": None, "usd": None}}}
            status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                      "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0,
                                 "tokens": None, "agent_runs": 0}}
            for outside in (None, os.path.join(tmp, "other")):
                values = {} if outside is None else {loop_paths.ENV_SPECS: outside}
                with mock.patch.dict(os.environ, values):
                    if outside is None:
                        os.environ.pop(loop_paths.ENV_SPECS, None)
                    self.assertTrue(project_run.run_session(ctx, status, "p"))
                with open(seen, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), specs, outside)

    def test_the_preflight_and_its_probe_session_get_the_specs_repo_too(self):
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            ctx = {"sessions_dir": tmp, "preflight": ["x"], "cfg": {"suite": []}, "specs": os.path.join(tmp, "specs")}
            with mock.patch.object(project_run, "check_run", side_effect=lambda *a: seen.append(a[4])), \
                    mock.patch.dict(os.environ, {loop_paths.ENV_SPECS: os.path.join(tmp, "other")}):
                project_run.run_preflight(ctx)
        self.assertEqual(seen[0][loop_paths.ENV_SPECS], ctx["specs"])


@unittest.skipUnless(hasattr(os, "waitid") and hasattr(os, "killpg"), "needs os.waitid to take away, and killpg")
class WithoutWaitid(unittest.TestCase):
    """With os.waitid taken away (as on Windows and macOS), a leftover grandchild does not hold the driver."""

    def setUp(self):
        """Take os.waitid away for the test."""
        real = os.waitid
        del os.waitid
        self.addCleanup(setattr, os, "waitid", real)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.marker = os.path.join(folder.name, "child")

    def test_communicate_returns_when_the_leader_exits_though_a_grandchild_holds_the_pipes(self):
        self.assertFalse(project_run.can_wait_unreaped())
        process = subprocess.Popen([sys.executable, "-c", LEFTOVER, self.marker], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(project_run.end_group, process, False)
        began = time.monotonic()
        self.assertEqual(project_run.communicate(process, 20), ("done\n", ""))
        self.assertLess(time.monotonic() - began, 10)
        project_run.end_group(process, grace=False)
        self.assertEqual(process.returncode, 0)
        self.assertTrue(gone(pid_in(self.marker)))

    def test_run_command_gives_the_exit_code_not_a_timeout(self):
        began = time.monotonic()
        self.assertEqual(project_run.run_command([sys.executable, "-c", LEFTOVER, self.marker], os.getcwd(),
                                                 timeout=20), 0)
        self.assertLess(time.monotonic() - began, 10)
        self.assertTrue(gone(pid_in(self.marker)))

    def test_a_large_output_written_just_before_the_exit_is_all_returned(self):
        code = "import sys\nsys.stdout.write('a' * 300000)\nsys.stderr.write('b' * 200000)\n"
        process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        out, err = project_run.communicate(process, 30)
        project_run.end_group(process, grace=False)
        self.assertEqual((len(out), len(err)), (300000, 200000))

    def test_a_leader_that_runs_past_the_limit_is_still_a_timeout(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(project_run.end_group, process, False)
        with self.assertRaises(subprocess.TimeoutExpired):
            project_run.communicate(process, 0.5)


class OutputCap(unittest.TestCase):
    """Each pipe keeps at most MAX_OUTPUT bytes, with os.waitid and without it; the rest is read and dropped."""

    def run_big(self):
        """Run a child that writes far more than the cap on stdout; return its stdout as communicate gives it."""
        process = subprocess.Popen([sys.executable, "-c", "import sys\nsys.stdout.write('a' * 200000)\n"],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   start_new_session=os.name != "nt")
        with mock.patch.object(project_run, "MAX_OUTPUT", 1000):
            out, err = project_run.communicate(process, 30)
        project_run.end_group(process, grace=False)
        self.assertEqual(process.returncode, 0)
        return out, err

    def test_the_output_is_capped(self):
        self.assertEqual(self.run_big(), ("a" * 1000, ""))

    def test_the_output_is_capped_without_waitid(self):
        with mock.patch.object(project_run, "can_wait_unreaped", return_value=False):
            self.assertEqual(self.run_big(), ("a" * 1000, ""))


class WindowsJob(unittest.TestCase):
    """On Windows each child joins a Job Object that ends its tree; the Windows calls are mocked here (not run)."""

    def kernel(self, assign=1):
        """Return a stand-in kernel32 whose calls succeed, AssignProcessToJobObject returning assign."""
        kernel = mock.Mock()
        kernel.CreateJobObjectW.return_value = 4242
        kernel.SetInformationJobObject.return_value = 1
        kernel.AssignProcessToJobObject.return_value = assign
        return kernel

    def join(self, kernel, platform="win32"):
        """Run join_job for a stand-in process on the named platform; return the process."""
        process = types.SimpleNamespace(_handle=99, pid=7)
        with mock.patch.object(project_run.sys, "platform", platform), \
                mock.patch.object(project_run.ctypes, "WinDLL", create=True, return_value=kernel) as loader:
            project_run.join_job(process)
        self.loader = loader
        return process

    def test_the_child_joins_a_job_that_kills_every_process_when_it_closes(self):
        kernel = self.kernel()
        process = self.join(kernel)
        self.assertEqual(process.job, (kernel, 4242))
        job, kind, limits, size = kernel.SetInformationJobObject.call_args.args
        self.assertEqual((job.value, kind), (4242, project_run.JOB_EXTENDED_LIMITS))
        self.assertEqual(limits._obj.BasicLimitInformation.LimitFlags, 0x2000)
        self.assertEqual(size, ctypes.sizeof(limits._obj))
        self.assertEqual(size, 144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112)
        self.assertEqual([arg.value for arg in kernel.AssignProcessToJobObject.call_args.args], [4242, 99])

    def test_ending_the_job_terminates_it_and_closes_the_handle_once(self):
        kernel = self.kernel()
        process = self.join(kernel)
        project_run.end_job(process)
        project_run.end_job(process)
        self.assertEqual([(call.args[0].value, call.args[1]) for call in kernel.TerminateJobObject.call_args_list],
                         [(4242, 1)])
        self.assertEqual([call.args[0].value for call in kernel.CloseHandle.call_args_list], [4242])
        self.assertIsNone(process.job)

    def test_a_job_that_cannot_be_joined_is_closed_and_taskkill_is_left_alone(self):
        kernel = self.kernel(assign=0)
        process = self.join(kernel)
        self.assertFalse(hasattr(process, "job"))
        self.assertEqual([call.args[0].value for call in kernel.CloseHandle.call_args_list], [4242])

    def test_off_windows_nothing_is_loaded(self):
        process = self.join(self.kernel(), platform="linux")
        self.loader.assert_not_called()
        self.assertFalse(hasattr(process, "job"))

    def test_end_group_on_windows_ends_the_job_before_taskkill(self):
        order = []
        process = mock.Mock(pid=7, stdout=None, stderr=None)
        with mock.patch.object(project_run.os, "name", "nt"), \
                mock.patch.object(project_run, "end_job", side_effect=lambda one: order.append("job")), \
                mock.patch.object(project_run.subprocess, "run", side_effect=lambda argv, **_: order.append(argv[0])):
            project_run.end_group(process, grace=False)
        self.assertEqual(order, ["job", "taskkill"])


if __name__ == "__main__":
    unittest.main()
