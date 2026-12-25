"""Windows process helpers for the driver: job objects for its children, and whether a process still runs."""
import contextlib
import ctypes
import os
import subprocess
import sys

from interpreter import agent_image  # noqa: F401  (project_run reads it from here)
from loop_paths_wincalls import alive_windows  # noqa: F401  (project_run reads it from here)
from loop_run_ended import SUSPENDED
from project_run_session import JOB_EXTENDED_LIMITS, job_limits


def taskkill(pid):
    """End a process tree with Windows' own taskkill, by its full path: a bare name is looked up in the current folder
    before PATH."""
    program = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "taskkill.exe")
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], executable=program, capture_output=True, timeout=30)


def resumer():
    """Return what lets a suspended child run (ntdll's NtResumeProcess), or None where a child is not suspended."""
    if sys.platform != "win32":
        return None
    try:
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = [ctypes.c_void_p]
        return resume
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def start_in_job(argv, join, **kwargs):
    """Start a child and put it in its job with `join` before it runs anything: on Windows it starts suspended, joins,
    then runs, so no process it starts is outside the job. One that cannot be let run is ended and an OSError raised."""
    resume = resumer()
    if resume:
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | SUSPENDED
    process = subprocess.Popen(argv, **kwargs)
    try:
        join(process)
        if resume and resume(ctypes.c_void_p(int(process._handle))) != 0:
            raise OSError("it stayed suspended")
    except BaseException:
        process.kill()
        raise
    return process


def join_job(process):
    """On Windows, put a just-started child in its own Job Object, so end_group ends its whole tree; else nothing.

    A Windows tree dissolves when its leader exits, so taskkill /T cannot find the grandchildren; a job keeps them.
    Best effort: a process the child starts before it joins is not in the job (start_in_job starts it suspended, so it
    starts none). Any failure leaves taskkill alone.
    """
    if sys.platform != "win32":
        return
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return
        limits = job_limits(ctypes)
        if not (kernel.SetInformationJobObject(ctypes.c_void_p(job), JOB_EXTENDED_LIMITS, ctypes.byref(limits),
                                               ctypes.sizeof(limits))
                and kernel.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(process._handle)))):
            kernel.CloseHandle(ctypes.c_void_p(job))
            return
        process.job = (kernel, job)
    except (OSError, AttributeError, TypeError, ValueError):
        return


def end_job(process):
    """End every process in the child's Job Object and close it; nothing when the child has none."""
    held = getattr(process, "job", None)
    if not held:
        return
    process.job = None
    kernel, job = held
    with contextlib.suppress(OSError, AttributeError, TypeError, ValueError):
        kernel.TerminateJobObject(ctypes.c_void_p(job), 1)
    with contextlib.suppress(OSError, AttributeError, TypeError, ValueError):
        kernel.CloseHandle(ctypes.c_void_p(job))
