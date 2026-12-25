"""Stop a run's own check, with what it started, when the run is dropped or over. Nothing else is touched."""
import contextlib
import os
import signal
import subprocess
import time

import lean_check
from process_start import start_time

GONE = 10  # seconds a stopped check has to let go of its lock
PROC = "/proc"  # where it is there, processes are read from it: a slim container has no ps
FAILS = (OSError, ValueError, subprocess.SubprocessError)  # a tool that is missing, slow or says something odd


def command_of(pid):
    """Return a process's command line as one text, "" when it cannot be read."""
    with contextlib.suppress(*FAILS):
        with open(f"{PROC}/{int(pid)}/cmdline", "rb") as handle:
            return handle.read().decode("utf-8", "surrogateescape").replace("\0", " ")
    try:
        done = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=10, check=False)
    except FAILS:
        return ""
    return done.stdout.strip()


def own(ctx):
    """Return the process of this run's check, else None.

    All must fit: a check holds the run's lock, the recorded process still has the start time it recorded itself, and
    (not read on Windows) its command line is lean_check.py on this project."""
    last = lean_check.job(ctx)
    pid, started = last.get("pid"), last.get("start")
    if not (lean_check.running(ctx) and isinstance(pid, int) and pid > 1 and started and start_time(pid) == started):
        return None
    if os.name != "nt":
        said = command_of(pid)
        if "lean_check.py" not in said or f" {ctx.repo} " not in f"{said} ":
            return None
    return pid


def parents():
    """Return (process, parent) of every process, from /proc where it is there, else from ps."""
    if os.path.isdir(PROC):
        found = []
        for entry in os.listdir(PROC):
            with contextlib.suppress(*FAILS, IndexError):  # gone meanwhile
                with open(f"{PROC}/{int(entry)}/stat", "rb") as handle:
                    found.append((int(entry), int(handle.read().rsplit(b")", 1)[1].split()[1])))
        return found
    done = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True, timeout=30,
                          encoding="utf-8", errors="replace", check=False)
    return [tuple(map(int, line.split())) for line in done.stdout.splitlines()]


def started_by(pid):
    """Return every process the given one started, and theirs (POSIX)."""
    children = {}
    for child, parent in parents():
        children.setdefault(parent, []).append(child)
    found, todo = [], [pid]
    while todo:
        more = children.get(todo.pop(), [])
        found, todo = found + more, todo + more
    return found


def kill(pid, how):
    """Send one signal; a process already gone is fine."""
    with contextlib.suppress(OSError):
        os.kill(pid, how)


def end(pid):
    """End the check and what it started. It is held still first, so that it starts nothing more meanwhile; whatever
    goes wrong while looking for what it started, the check itself is ended."""
    if os.name == "nt":
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        try:
            subprocess.run([taskkill, "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=30, check=False)
        except FAILS:
            kill(pid, signal.SIGTERM)  # Windows: ends the process
        return
    kill(pid, signal.SIGSTOP)
    try:
        with contextlib.suppress(*FAILS):
            for one in started_by(pid):
                kill(one, signal.SIGKILL)
    finally:
        kill(pid, signal.SIGKILL)


def stop(ctx):
    """Stop this run's check; say whether none is at work now."""
    if not lean_check.running(ctx):
        return True
    pid = own(ctx)
    if not pid:
        return False
    end(pid)
    until = time.monotonic() + GONE
    while lean_check.running(ctx) and time.monotonic() < until:
        time.sleep(0.05)
    return not lean_check.running(ctx)
