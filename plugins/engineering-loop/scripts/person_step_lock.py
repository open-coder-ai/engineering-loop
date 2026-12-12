"""The lock on the per-line grant folder: a stale lock is taken over by one waiter."""
import contextlib
import os
import time

LOCK_NAME = ".lock"  # in GRANT_DIR: held while a session's grants are deleted and one is written
LOCK_TRIES, LOCK_WAIT, LOCK_STALE = 100, 0.05, 30  # tries, seconds between them, seconds before a lock is stale


class GrantError(OSError):
    """A grant that cannot be written safely (an OSError, so the hook already refuses on it)."""


def stale(path):
    """Say whether a lock file is older than LOCK_STALE seconds."""
    try:
        return time.time() - os.path.getmtime(path) > LOCK_STALE
    except OSError:
        return False


def take_over(path):
    """Remove a stale lock so that one waiter alone does: the takeover file (made with O_EXCL) is a mutex around the
    check and the removal, and only its holder removes the lock, so a lock another waiter just made is never taken."""
    mutex = path + ".takeover"
    try:
        handle = os.open(mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if stale(mutex):  # its holder died: one rename moves it aside for whoever wins it
            try:
                aside = f"{mutex}.{os.getpid()}.{time.monotonic_ns()}"
                os.rename(mutex, aside)
                if not stale(aside):  # a fresh one was made between the look and the rename: it goes back
                    try:
                        os.link(aside, mutex)  # fails, and leaves the newer one, if another has been made since
                    except OSError:
                        pass
                os.remove(aside)
            except OSError:
                pass
        return
    try:
        if stale(path):
            os.remove(path)
    except OSError:
        pass
    finally:
        os.close(handle)
        try:
            os.remove(mutex)
        except OSError:
            pass


@contextlib.contextmanager
def grants_locked(folder):
    """Hold the grant folder's lock, so two hook calls of one session cannot delete and write at once (GrantError when
    it is held past the tries; a lock older than LOCK_STALE seconds is taken over by one waiter, take_over)."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, LOCK_NAME)
    for _ in range(LOCK_TRIES):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if stale(path):
                take_over(path)
                continue
            time.sleep(LOCK_WAIT)
    else:
        raise GrantError("another grant is being written")
    try:
        yield
    finally:
        os.close(handle)
        try:
            os.remove(path)
        except OSError:
            pass
