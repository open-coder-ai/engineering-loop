"""The baseline's lock: the path it guards, the way it is taken, and the error a failed store raises."""
import contextlib
import glob
import os
import stat
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

import loop_paths
from gate_confread_keys import BASELINE

def baseline_path():
    """Return where the baseline is kept: the person's loop home."""
    return os.path.join(loop_paths.home(), BASELINE)


# never follow a link, never block on a pipe (each where the system has the flag)
OPEN_SAFELY = (os.O_NOFOLLOW if hasattr(os, "O_NOFOLLOW") else 0) | (os.O_NONBLOCK if hasattr(os, "O_NONBLOCK") else 0)
LOCK_TRIES, LOCK_WAIT = 250, 0.02  # about 5 seconds of waiting for another process that is writing a reading


class StoreFailed(Exception):
    """A reading could not be recorded: path is what stopped it, why says how, fix says who clears it."""

    def __init__(self, path, why, fix):
        super().__init__(f"{path} {why}")
        self.path, self.why, self.fix = path, why, fix


def busy(error):
    """Say whether an error is Windows answering "access denied" for a file another process is creating or removing at
    that moment: it passes within the wait, so it is tried again, and refused only when it lasts the whole wait."""
    return os.name == "nt" and isinstance(error, PermissionError)


def lock_taken(descriptor):
    """Try to take an exclusive lock on an open file without waiting; say whether it was taken."""
    try:
        if fcntl is not None:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        elif msvcrt is not None:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def locked():
    """Hold the baseline's lock while one reading is added: two processes that first see two repos at once must not
    each write the whole record from what they read, or one entry is lost (and its repo then looks read-but-gone).

    The lock is the operating system's lock on a plain file that stays where it is: it is released when its holder
    ends or dies, so there is no stale lock to take over and nothing is ever moved aside or removed. A file that is not
    a plain file (a folder, a pipe, a link) is never opened; a lock held by another process past about 5 seconds is
    waited for, then refused. Raises StoreFailed, naming the path and who clears it, when the lock cannot be held."""
    path = baseline_path() + ".lock"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except OSError as error:
        raise StoreFailed(os.path.dirname(path), "cannot be made", "a person makes the loop home writable, then reruns "
                          "the command") from error
    for leaked in glob.glob(glob.escape(path) + ".stale.*"):  # left by an earlier version of the lock
        with contextlib.suppress(OSError):
            if stat.S_ISREG(os.lstat(leaked).st_mode):
                os.remove(leaked)
    flags = os.O_RDWR | os.O_CREAT | OPEN_SAFELY
    descriptor, blocked = None, None
    for _ in range(LOCK_TRIES):
        try:
            seen = os.lstat(path)
        except FileNotFoundError:
            seen = None
        except OSError as error:
            blocked = StoreFailed(path, "cannot be read", "a person removes it, then reruns the command")
            if not busy(error):
                raise blocked from error
            time.sleep(LOCK_WAIT)
            continue
        if seen is not None and not stat.S_ISREG(seen.st_mode):
            raise StoreFailed(path, "is not a plain file", "a person removes it, then reruns the command")
        try:
            descriptor = os.open(path, flags, 0o600)
        except OSError as error:
            blocked = StoreFailed(path, "cannot be opened", "a person removes it or makes it writable, then reruns the "
                                  "command")
            if not busy(error):
                raise blocked from error
            time.sleep(LOCK_WAIT)
            continue
        held = os.fstat(descriptor)
        if stat.S_ISREG(held.st_mode) and lock_taken(descriptor):
            try:
                now = os.lstat(path)
            except FileNotFoundError:
                now = None
            if now is not None and (now.st_dev, now.st_ino) == (held.st_dev, held.st_ino):
                break  # the file that was locked is the one at the path
        os.close(descriptor)
        descriptor = None
        time.sleep(LOCK_WAIT)
    if descriptor is None:
        raise blocked or StoreFailed(path, "is held by another process", "wait a moment, then rerun the command")
    try:
        yield path
    finally:
        os.close(descriptor)  # the system releases the lock; the file stays
