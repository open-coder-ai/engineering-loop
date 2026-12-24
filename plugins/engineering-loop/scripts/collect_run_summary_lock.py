"""The lock files of collect_run_summary: one holder at a time, and a dead holder's lock cleared by one waiter only."""
import contextlib
import os
import socket
import sys
import time

import loop_paths
from gate_base_files import remove_waiting

LOCK_BUSY = 3  # the exit code of a caller that gave up waiting for a lock (a refusal: it recorded nothing)
STALE = 120  # seconds after which a lock's holder is taken to have died


def holder_gone(path):
    """Say whether the lock file names a holder (`pid host`) on this host that is no longer running. A lock that names
    none (an older one, or one not yet written) or one from another host or a system with no way to ask is not."""
    if os.name == "nt":  # os.kill(pid, 0) is a console event there, not a question
        return False
    try:
        with open(path, encoding="ascii") as handle:
            pid, host = handle.read(200).split()
        pid = int(pid)
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if host != socket.gethostname() or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def is_stale(path):
    """Say whether a lock is stale: older than STALE seconds, or held by a process that has gone. A lock that is gone is
    not stale."""
    try:
        return time.time() - os.path.getmtime(path) > STALE or holder_gone(path)
    except OSError:
        return False


def clear_stale(path):
    """Remove a stale lock. Two waiters that both saw it stale must not both remove it: the second would take away the
    fresh lock the first one's successor just made. So one waiter at a time holds `<path>.reap`, and looks again at the
    lock under it; a lock that is fresh by then stays. A reap file left by a dead waiter is cleared the same way."""
    reap = path + ".reap"
    try:
        os.close(os.open(reap, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError:
        if is_stale(reap):
            with contextlib.suppress(OSError):
                os.remove(reap)
        return
    try:
        if is_stale(path):
            with contextlib.suppress(OSError):
                os.remove(path)
    finally:
        with contextlib.suppress(OSError):
            os.remove(reap)


@contextlib.contextmanager
def hold(path, wait, label, hint):
    """Hold the lock file at `path`, waiting at most `wait` seconds; a wait that ends prints `error: <label>: ...` with
    the hint and exits LOCK_BUSY, so the caller can refuse where the run sees it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    last = None
    for _ in range(max(1, int(wait / 0.05))):
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with contextlib.suppress(OSError):
                os.write(descriptor, f"{os.getpid()} {socket.gethostname()}".encode("ascii", "replace"))
            os.close(descriptor)
            break
        except OSError as error:
            if not loop_paths.lock_busy(error):
                raise
            last = error
            if is_stale(path):
                clear_stale(path)
            time.sleep(0.05)
    else:
        print(f"error: {label}: " + loop_paths.lock_message(path, last, hint), file=sys.stderr)
        sys.exit(LOCK_BUSY)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            remove_waiting(path)  # left behind, it blocks the next run
