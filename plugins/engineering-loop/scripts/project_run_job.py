"""Windows process helpers for the driver: job objects for its children, and whether a process still runs."""
import contextlib
import ctypes
import sys

from project_run_session import JOB_EXTENDED_LIMITS, job_limits


def join_job(process):
    """On Windows, put a just-started child in its own Job Object, so end_group ends its whole tree; else nothing.

    A Windows tree dissolves when its leader exits, so taskkill /T cannot find the grandchildren; a job keeps them.
    Best effort: a process the child starts before it joins is not in the job. Any failure leaves taskkill alone.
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


def alive_windows(pid):
    """Say whether a Windows process is still running: one that has exited can still be opened while anything holds a
    handle to it (its parent's Popen, say), so its exit code must be STILL_ACTIVE (259) too."""
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
    finally:
        kernel.CloseHandle(handle)
