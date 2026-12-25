"""The lock on the per-line grant folder (a stale lock is taken over by one waiter), and the wait for a held file."""
import contextlib
import json
import os
import time

from loop_paths_files import NotSet

LOCK_NAME = ".lock"  # in GRANT_DIR: held while a session's grants are deleted and one is written
LOCK_TRIES, LOCK_WAIT, LOCK_STALE = 100, 0.05, 30  # tries, seconds between them, seconds before a lock is stale


WINDOWS = os.name == "nt"
HELD_TRIES, HELD_WAIT = 100, 0.02  # about 2 seconds


class GrantError(OSError):
    """A grant that cannot be written safely (an OSError, so the hook already refuses on it)."""


class Held(GrantError):
    """A file Windows still refused after the whole wait."""


def waiting(call, *args):
    """Run a file call, and on Windows wait out PermissionError: a file another program has open for a moment (a second
    hook, a virus scanner) refuses open, replace and remove. Every other error, and any on another system, raises as
    before; a refusal that lasts the whole wait raises Held."""
    for attempt in range(HELD_TRIES):
        try:
            return call(*args)
        except PermissionError as error:
            if not WINDOWS:
                raise
            if attempt == HELD_TRIES - 1:
                raise Held(f"{error}; it stayed refused for the whole wait: run the command again, and if it repeats, "
                           "see what holds that file open (another session, a virus scanner) or who may write it"
                           ) from error
            time.sleep(HELD_WAIT)


def read_text(path):
    """Return a file's UTF-8 text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def record_text(path):
    """Return the text of a record that is written back changed, or None when there is no such file, and for nothing
    else: os.path.exists answers no for any error of the look too, and the record would then be written back without
    what it held. A refusal, as Windows gives one for a moment, is waited out (Held when it lasts); others raise."""
    try:
        return waiting(read_text, path)
    except FileNotFoundError:
        return None


def names_held(path, writing):
    """Return the names a record's list holds; one that cannot be read is empty, or NotSet before it is written back."""
    try:
        found = json.loads(record_text(path) or "[]")
    except (OSError, ValueError) as error:
        if writing:
            raise NotSet(f"cannot read {path} ({error}); nothing was written") from error
        found = []
    return {item for item in found if isinstance(item, str)} if isinstance(found, list) else set()


def stale(path):
    """Say whether a lock file is older than LOCK_STALE seconds."""
    try:
        return time.time() - os.path.getmtime(path) > LOCK_STALE
    except OSError:
        return False


def remove_stale(path):
    """Remove a lock that is stale at this try, so one made while an earlier try was refused is left."""
    if stale(path):
        os.remove(path)


def take_over(path):
    """Remove a stale lock so that one waiter alone does: the takeover file (made with O_EXCL) is a mutex around the
    check and the removal, and only its holder removes the lock, so a lock another waiter just made is never taken."""
    mutex = path + ".takeover"
    try:
        handle = waiting(os.open, mutex, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if stale(mutex):  # its holder died: one rename moves it aside for whoever wins it
            try:
                aside = f"{mutex}.{os.getpid()}.{time.monotonic_ns()}"
                waiting(os.rename, mutex, aside)
                if not stale(aside):  # a fresh one was made between the look and the rename: it goes back
                    try:
                        os.link(aside, mutex)  # fails, and leaves the newer one, if another has been made since
                    except OSError:
                        pass
                waiting(os.remove, aside)
            except Held:
                raise
            except OSError:
                pass
        return
    try:
        waiting(remove_stale, path)
    except Held:
        raise
    except OSError:
        pass
    finally:
        os.close(handle)
        try:
            waiting(os.remove, mutex)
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
            handle = waiting(os.open, path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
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
            waiting(os.remove, path)
        except OSError:
            pass
