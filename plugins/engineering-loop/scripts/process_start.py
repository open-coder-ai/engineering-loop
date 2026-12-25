"""A process's start time, by which a recorded process is told from one that reuses its number. It stays without the
project add-on: the light loop's check and the driver both read it."""
import ctypes
import os
import subprocess


def proc_start(pid):
    """Return a process's start time from /proc (Linux), or None."""
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as handle:
            fields = handle.read().rpartition(b")")[2].split()  # after the name, which may hold any byte
    except (OSError, ValueError):
        return None
    return fields[19].decode("ascii", "replace") if len(fields) > 19 else None


def windows_start(pid):
    """Return a process's creation time from GetProcessTimes (Windows), or None."""
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        times = [ctypes.c_uint64() for _ in range(4)]
        try:
            ok = kernel.GetProcessTimes(ctypes.c_void_p(handle), *[ctypes.byref(value) for value in times])
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
        return str(times[0].value) if ok else None
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def ps_start(pid):
    """Return a process's start time from ps (macOS and other POSIX systems), or None."""
    try:
        done = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return " ".join(done.stdout.split()) or None


def other_start(pid):
    """Return a process's start time where there is no /proc, or None."""
    return windows_start(pid) if os.name == "nt" else ps_start(pid)


def start_time(pid):
    """Return a process's start time as text on Linux, Windows and macOS, or None when it cannot be read."""
    return proc_start(pid) or other_start(pid)
