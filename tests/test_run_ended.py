"""A git that runs out of time is really ended. On Windows `subprocess.run` ends the first process only and then waits
for the pipe the one it started holds. On Linux a stand-in takes the Job Object's place, so what is proven here is what
the runner does with a job; how Windows itself answers is proven by the last class, which runs only there."""
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import loop_run_ended  # noqa: E402

HELD = 600  # seconds the second process holds the pipe: far past GONE, so it never ends by itself while waited for
GONE = 120  # seconds an ended process is waited for: the wait stops when it is gone; no loaded machine needs these
QUICK = 45  # a call that waited for it would take HELD
LIMIT = 10  # the time given: enough for one Python to start another and write its pid on a loaded machine
WRAPPER = ("import subprocess, sys, time\n"
           "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(%d)'])\n"
           "with open(sys.argv[1], 'w') as handle:\n    handle.write(str(child.pid))\n"
           "print('started', flush=True)\ntime.sleep(%d)\n") % (HELD, HELD)
LEAVE = ("import subprocess, sys\n"
         "quiet = subprocess.DEVNULL\n"
         "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(%d)'], stdin=quiet,\n"
         "                         stdout=quiet, stderr=quiet)\n"
         "with open(sys.argv[1], 'w') as handle:\n    handle.write(str(child.pid))\n") % HELD


def alive(pid):
    """Say whether a process still runs (a zombie or a dead one does not)."""
    if os.name == "nt":
        import loop_paths_wincalls  # noqa: PLC0415
        return loop_paths_wincalls.alive_windows(pid)
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            return handle.read().rsplit(b")", 1)[1].split()[0] not in (b"Z", b"X", b"x")
    except (FileNotFoundError, ProcessLookupError):  # ProcessLookupError: it ended between the open and the read
        if os.path.isdir("/proc/self"):
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class StandIn(loop_run_ended.NoJob):
    """A job that ends the second process by the pid the first wrote down, or (holds_on) leaves it outside."""

    def __init__(self, record, holds_on=False):
        self.record, self.holds_on, self.calls = record, holds_on, []

    def adopt(self, process):
        self.calls.append("adopt")

    def end(self):
        self.calls.append("end")
        if not self.holds_on:
            os.kill(second(self.record), signal.SIGTERM)

    def close(self):
        self.calls.append("close")


def second(record):
    """Return the pid the first process wrote down."""
    with open(record, encoding="ascii") as handle:
        return int(handle.read())


def state_of(pid):
    """Return what the system says of a process that was to end: its state and its blocked and ignored signals."""
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8", errors="replace") as handle:
            return ", ".join(line.strip() for line in handle if line.startswith(("State", "Sig", "ShdPnd")))
    except OSError as error:
        return f"status not read ({type(error).__name__})"


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.record = os.path.join(folder.name, "second.pid")
        self.argv = [sys.executable, "-c", WRAPPER, self.record]
        self.addCleanup(self.end_second)

    def end_second(self):
        if os.path.exists(self.record) and alive(second(self.record)):
            os.kill(second(self.record), signal.SIGTERM)

    def assert_gone(self):
        """Wait for the second process to end, and fail with what it is doing when it does not."""
        pid = second(self.record)
        until = time.monotonic() + GONE
        running = alive(pid)
        while running and time.monotonic() < until:
            time.sleep(0.05)
            running = alive(pid)
        self.assertFalse(running, f"process {pid} still runs after {GONE} s: {state_of(pid)}")


@unittest.skipIf(os.name == "nt", "a made /proc state line; Windows has none")
class MadeStates(Base):
    def test_a_dead_or_zombie_state_is_an_end_and_the_others_are_not(self):
        for state, running in ((b"Z", False), (b"X", False), (b"x", False), (b"R", True), (b"S", True)):
            line = b"4242 (a) name) " + state + b" 1 1\n"
            made = mock.patch("builtins.open", lambda *a, line=line, **k: io.BytesIO(line))
            with self.subTest(state=state), made:
                self.assertIs(alive(4242), running)

    def test_assert_gone_judges_by_the_answer_that_ended_the_wait(self):
        with open(self.record, "w", encoding="ascii") as handle:
            handle.write("4242")
        with mock.patch(f"{__name__}.alive", side_effect=[False, True]):
            self.assert_gone()
        os.remove(self.record)  # made up: the cleanup must not signal it


@unittest.skipIf(os.name == "nt", "the stand-in is for where there is no Job Object")
class WithAStandInJob(Base):
    def windows(self, job, grace=GONE):
        """Take the Windows way with this job. The pipes of an ended process are waited for until it is gone."""
        for name, value in (("windows", lambda: True), ("job", lambda: job), ("GRACE", grace)):
            patch = mock.patch.object(loop_run_ended, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_at_the_timeout_the_job_is_ended_and_the_output_so_far_is_kept(self):
        job = StandIn(self.record)
        self.windows(job)
        with self.assertRaises(subprocess.TimeoutExpired) as late:
            loop_run_ended.run_ended(self.argv, capture_output=True, text=True, timeout=LIMIT)
        self.assertEqual((job.calls, late.exception.output), (["adopt", "end", "close"], "started\n"))
        self.assert_gone()

    def test_a_process_that_stays_outside_the_job_and_holds_the_pipe_is_not_waited_for(self):
        self.windows(StandIn(self.record, holds_on=True), grace=1)  # a holder outside the job: given up on
        with self.assertRaises(subprocess.TimeoutExpired):
            loop_run_ended.run_ended(self.argv, capture_output=True, timeout=LIMIT)
        self.assertTrue(alive(second(self.record)))  # the call is back while the holder still runs: not waited for

    def test_the_gates_own_runner_ends_it_too_and_its_clock_reads_as_spent(self):
        job = StandIn(self.record)
        self.windows(job)
        with gate_base.within(LIMIT) as clock:
            with self.assertRaises(subprocess.TimeoutExpired):
                subprocess.run(self.argv, capture_output=True, text=True, check=False)
            self.assertTrue(clock["expired"])
        self.assertIn("end", job.calls)
        self.assert_gone()

    def test_under_the_gates_runner_a_stage_start_is_held_to_the_hooks_clock(self):
        job = StandIn(self.record)
        self.windows(job)
        with gate_base.within(LIMIT) as clock:
            with self.assertRaises(subprocess.TimeoutExpired):
                loop_run_ended.run_ended(self.argv, capture_output=True, text=True, timeout=HELD)
            self.assertTrue(clock["expired"])
        self.assertIn("end", job.calls)
        self.assert_gone()

    def test_a_run_that_finishes_ends_nothing_and_answers_as_subprocess_run_does(self):
        job = StandIn(self.record)
        self.windows(job)
        echo = [sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read()); sys.exit(3)"]
        options = {"input": "a\nb", "capture_output": True, "text": True, "timeout": 30}
        done, plain = loop_run_ended.run_ended(echo, **options), subprocess.run(echo, check=False, **options)
        self.assertEqual((done.args, done.returncode, done.stdout, done.stderr),
                         (plain.args, plain.returncode, plain.stdout, plain.stderr))
        with self.assertRaises(subprocess.CalledProcessError):
            loop_run_ended.run_ended(echo, check=True, **options)
        self.assertNotIn("end", job.calls)


class OffWindows(unittest.TestCase):
    def test_the_runner_is_handed_the_call_as_it_came(self):
        seen = []
        with mock.patch.object(loop_run_ended, "windows", lambda: False):
            loop_run_ended.bounded(lambda *args, **kwargs: seen.append((args, kwargs)))(["x"], timeout=1, check=True)
            self.assertIsInstance(loop_run_ended.job(), loop_run_ended.NoJob)
            self.assertEqual(loop_run_ended.job().flags, 0)
        self.assertEqual(seen, [((["x"],), {"timeout": 1, "check": True})])

    def test_a_program_that_cannot_be_let_run_is_ended_and_said(self):
        job = loop_run_ended.Job.__new__(loop_run_ended.Job)
        job.flags, job.handle, job.kernel = loop_run_ended.SUSPENDED, object(), mock.Mock()
        job.resume = lambda held: 1
        process = mock.Mock(_handle=7)
        with self.assertRaises(OSError):
            job.adopt(process)
        process.kill.assert_called_once_with()


@unittest.skipUnless(os.name == "nt", "only Windows can show how Windows ends a process tree")
class OnWindows(Base):
    def test_a_program_that_runs_out_of_time_is_ended_with_what_it_started(self):
        began = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            loop_run_ended.run_ended(self.argv, capture_output=True, timeout=LIMIT)
        self.assertLess(time.monotonic() - began, QUICK)
        self.assert_gone()

    def test_a_run_that_finishes_leaves_what_it_started_running(self):
        done = loop_run_ended.run_ended([sys.executable, "-c", LEAVE, self.record], capture_output=True, timeout=QUICK)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(alive(second(self.record)))


if __name__ == "__main__":
    unittest.main()
