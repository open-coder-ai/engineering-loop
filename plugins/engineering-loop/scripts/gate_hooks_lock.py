"""The hook-seen lock: who holds it, whether that call is gone, and taking a stale one over."""
import glob
import os
import stat
import time

from loop_paths_wincalls import (GENERIC_READ, OPEN_EXISTING, OPEN_REPARSE_POINT, SHARE_DELETE, SHARE_READ,
                                 SHARE_WRITE, Kernel)

WINDOWS = os.name == "nt"


def open_lock(path):
    """Open a lock file to read it. Windows removes no file that someone has open without sharing delete, as open()
    does, so waiters that keep reading a lock would keep its holder from removing it: delete is shared there."""
    if not WINDOWS:
        return open(path, encoding="ascii", errors="replace")
    kernel = Kernel()
    handle = kernel.create(kernel.extend(path), GENERIC_READ, SHARE_READ | SHARE_WRITE | SHARE_DELETE, OPEN_EXISTING,
                           OPEN_REPARSE_POINT)
    return os.fdopen(kernel.to_fd(handle, os.O_RDONLY), encoding="ascii", errors="replace")


def not_a_file(path):
    """Say whether something other than a regular file is at the path (one look, so a lock taken or put back as it is
    read is no answer: it is gone, or a file)."""
    try:
        return not stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def holder_gone(holder):
    """Say whether the call that wrote a lock (its text starts with the process number, a colon) is a process that no
    longer exists. Windows is asked for the process (a signal 0 there is not a question); POSIX is sent signal 0; for
    any other system, and for any text without a number, no."""
    pid = holder.partition(":")[0] if ":" in holder else ""
    if not pid.isdigit() or int(pid) in (0, os.getpid()) or int(pid) > 0xFFFFFFFF:
        return False
    if os.name == "nt":
        from loop_paths_lock import alive
        try:
            return not alive(int(pid))
        except (OSError, AttributeError, TypeError, ValueError):
            return False
    if os.name != "posix":
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return True
    except (OSError, OverflowError, ValueError):
        return False  # alive, or not ours to ask about
    return False


def break_stale_lock(lock, dead=None):
    """Take a lock older than 30 seconds out of the way; return False when a newer lock could not be put back.

    With dead (the text of a lock whose process is gone), age does not matter: the lock is removed when it still holds
    that text, and linked back when another call took it since.

    The lock is renamed first, so one waiter wins, and its age is judged on the file it has: a lock taken since the
    waiter looked is linked back. Known limit: between the rename and the link the path is free, so a third call can
    take it and two calls hold the lock at once (a count can be lost); closing that takes an operating system lock.
    The same limit covers a breaker that stalls over 30 seconds there: the sweep can then remove the displaced lock.
    A stale file left by a call that stopped mid-break is removed once it is 30 seconds old."""
    try:
        for name in glob.glob(glob.escape(lock) + ".*.stale"):
            try:
                if time.time() - os.stat(name).st_mtime > 30:
                    os.remove(name)
            except OSError:
                pass
        if dead is None and time.time() - os.stat(lock).st_mtime <= 30:
            return True
        taken = f"{lock}.{os.urandom(8).hex()}.stale"
        os.rename(lock, taken)
    except OSError:
        return True
    try:
        if time.time() - os.stat(taken).st_mtime > 30 or dead is not None and lock_holder(taken) == dead:
            (os.rmdir if os.path.isdir(taken) and not os.path.islink(taken) else os.remove)(taken)
            return True
        os.link(taken, lock)
    except FileExistsError:
        pass
    except OSError:
        return not os.path.exists(taken)
    try:
        os.remove(taken)
    except OSError:
        pass
    return True


def lock_holder(lock):
    """Return the owner a lock file names, '' while its taker has not written it yet, or None when there is none."""
    try:
        with open_lock(lock) as handle:
            return handle.read()
    except OSError:
        return None
