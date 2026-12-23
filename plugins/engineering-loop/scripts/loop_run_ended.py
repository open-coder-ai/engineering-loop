"""Start a program so that a time that runs out ends everything it started; only Windows needs it.

There `subprocess.run(timeout=)` ends the first process only (Git\\cmd\\git.exe starts the real git) and then waits,
without a limit, for the pipes the other one holds. Elsewhere every start here is the one it was."""
import contextlib
import ctypes
import functools
import subprocess
import sys

RUN = subprocess.run  # as imported: the gate swaps subprocess.run for its own while its hook runs
SUSPENDED = 0x4  # CREATE_SUSPENDED: the program starts no child before it is in the job
GRACE = 2  # seconds the pipes are waited for after the end; a process that still holds them is left, not waited for
FAILED = (OSError, AttributeError, TypeError, ValueError)


def windows():
    """Say whether this is Windows."""
    return sys.platform == "win32"


class NoJob:
    """What stands for a job where the system needs none: a start as it was, and nothing more to end."""

    flags = 0

    def adopt(self, process):
        """Nothing to do."""

    def end(self):
        """Nothing to end."""

    def close(self):
        """Nothing to close."""


class Job(NoJob):
    """A Windows Job Object for one program and what it starts. It sets no limit, so closing it ends nothing (a helper
    git leaves running goes on); only end() does. Best effort: without it the start is a plain one."""

    def __init__(self):
        self.kernel = self.handle = self.resume = None
        with contextlib.suppress(*FAILED):
            resume = ctypes.WinDLL("ntdll").NtResumeProcess
            resume.argtypes = [ctypes.c_void_p]
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateJobObjectW.restype = ctypes.c_void_p
            handle = kernel.CreateJobObjectW(None, None)
            if handle:
                self.kernel, self.handle, self.resume, self.flags = kernel, ctypes.c_void_p(handle), resume, SUSPENDED

    def adopt(self, process):
        """Put a program started with `flags` in the job and let it run. One that cannot be let run is ended and an
        OSError raised; one that cannot join the job runs outside it."""
        if not self.flags:
            return
        try:
            held = ctypes.c_void_p(int(process._handle))
            with contextlib.suppress(*FAILED):
                self.kernel.AssignProcessToJobObject(self.handle, held)
            if self.resume(held) != 0:
                raise OSError("a program could not be started: it stayed suspended")
        except BaseException:
            process.kill()
            raise

    def end(self):
        """End every process in the job."""
        if self.handle:
            with contextlib.suppress(*FAILED):
                self.kernel.TerminateJobObject(self.handle, 1)

    def close(self):
        """Close the job's handle."""
        if self.handle:
            with contextlib.suppress(*FAILED):
                self.kernel.CloseHandle(self.handle)
            self.handle = None


def job():
    """Return the job for one start."""
    return Job() if windows() else NoJob()


def ended(runner, *popenargs, **kwargs):
    """Run as `runner` (subprocess.run) does. On Windows with a timeout: end the whole tree when the time is out, wait
    at most GRACE more for its output, and raise TimeoutExpired."""
    if not windows() or kwargs.get("timeout") is None:
        return runner(*popenargs, **kwargs)
    limit, data, check = kwargs.pop("timeout"), kwargs.pop("input", None), kwargs.pop("check", False)
    if data is not None:
        kwargs["stdin"] = subprocess.PIPE
    if kwargs.pop("capture_output", False):
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    held = job()
    try:
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | held.flags
        # no `with`: leaving it closes the pipes and waits, which is what must not happen after a time that ran out
        process = subprocess.Popen(*popenargs, **kwargs)
        held.adopt(process)
        try:
            out, err = process.communicate(data, timeout=limit)
        except subprocess.TimeoutExpired as late:
            held.end()
            process.kill()
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                late.output, late.stderr = process.communicate(timeout=GRACE)
            raise
        except BaseException:
            held.end()
            process.kill()
            raise
    finally:
        held.close()
    if check and process.returncode:
        raise subprocess.CalledProcessError(process.returncode, process.args, out, err)
    return subprocess.CompletedProcess(process.args, process.returncode, out, err)


def bounded(runner):
    """Return `runner` with a timeout that holds on Windows too."""
    return functools.partial(ended, runner)


def run_ended(*popenargs, **kwargs):
    """subprocess.run with a timeout that holds on Windows too. Under the gate's runner the call is left to it: it holds
    the hook's clock and ends the tree itself."""
    if subprocess.run is not RUN:
        return subprocess.run(*popenargs, **kwargs)
    return ended(RUN, *popenargs, **kwargs)
