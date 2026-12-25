"""Stop a run's own check, with what it started, when the run is dropped or over. Nothing else is touched."""
import contextlib
import os
import signal
import subprocess
import time

import lean_check
from project_trust import start_time

GONE = 10  # seconds a stopped check has to let go of its lock


def command_of(pid):
    """Return a process's command line as one text, "" when it cannot be read."""
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as handle:
            return handle.read().decode("utf-8", "surrogateescape").replace("\0", " ")
    except OSError:
        pass
    done = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True,
                          errors="replace", timeout=10, check=False)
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


def started_by(pid):
    """Return every process the given one started, and theirs (POSIX)."""
    done = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True, timeout=30,
                          check=False)
    children = {}
    for line in done.stdout.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    found, todo = [], [pid]
    while todo:
        more = children.get(todo.pop(), [])
        found, todo = found + more, todo + more
    return found


def end(pid):
    """End the check and what it started. It is held still first, so that it starts nothing more meanwhile."""
    if os.name == "nt":
        taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
        subprocess.run([taskkill, "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=30, check=False)
        return
    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGSTOP)
    for one in [*started_by(pid), pid]:
        with contextlib.suppress(OSError):
            os.kill(one, signal.SIGKILL)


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
