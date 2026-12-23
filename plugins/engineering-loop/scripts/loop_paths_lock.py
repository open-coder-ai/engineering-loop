"""The reservation lock of a project folder: one holder at a time, refreshed while held, released only by its holder."""
import os
import threading
import time
import uuid

from loop_paths_records import Failed, lock_busy, lock_message

LOCK = ".reserve.lock"
LOCK_STALE = 120  # seconds with no refresh after which a reservation lock is taken to have no holder
LOCK_BEAT = 20  # seconds between the holder's refreshes of its lock's time
LOCK_TRIES = 1200  # tries, 0.05 s apart, to take a reservation lock
RELEASE_TRIES = 100  # tries, 0.02 s apart, to remove a lock a waiter has open (Windows)


class Held(str):
    """The path of a held reservation lock; `token` is what the file holds (only the holder removes it) and `beat` the
    thread that refreshes the file's time while it is held."""
    token = ""
    stop = None


def holds(lock):
    """True when the lock file still holds this holder's token."""
    try:
        with open(lock, encoding="utf-8") as handle:
            return handle.read(96).split(" ")[0] == lock.token
    except (OSError, ValueError):
        return False


def keep_fresh(lock, stop):
    """Touch the lock file every LOCK_BEAT seconds until stopped or until it is no longer this holder's; one failed
    touch (a file another process holds open for a moment) is tried again at the next beat."""
    while not stop.wait(LOCK_BEAT):
        if not holds(lock):
            return
        try:
            os.utime(lock)
        except OSError:
            continue


def alive(pid):
    """Say whether a process is running (a stopped one is)."""
    if os.name == "nt":
        from loop_paths_wincalls import alive_windows
        return alive_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # not ours to signal, but there
    return True


def holder_alive(path):
    """True when the lock file names a running process (a holder stopped with Ctrl-Z still holds its lock)."""
    try:
        with open(path, encoding="utf-8") as handle:
            return alive(int(handle.read(96).split(" ")[1]))
    except (OSError, ValueError, IndexError):
        return False


def take_over(path):
    """Remove a lock nobody has refreshed for LOCK_STALE seconds and whose holder is gone. The file is moved aside first
    and looked at there: when it was refreshed in the meantime (or is another file) it is put back, so a refresh that
    lands between the check and the removal never loses the lock."""
    try:
        if holder_alive(path):
            return
        seen = os.stat(path)
        if time.time() - seen.st_mtime <= LOCK_STALE:
            return
        moved = f"{path}.{uuid.uuid4().hex[:8]}.taken"
        os.rename(path, moved)
    except OSError:
        return
    try:
        now = os.stat(moved)
        if (now.st_ino, now.st_mtime_ns) != (seen.st_ino, seen.st_mtime_ns):
            os.link(moved, path)  # refused when a new lock is there already: that one stays
    except OSError:
        pass
    finally:
        try:
            os.remove(moved)
        except OSError:
            pass


def locked(folder):
    """Take the project folder's reservation lock, so two runs on one machine cannot pick the same number. The lock
    holds its holder's token and is refreshed while held, so only a lock whose holder is gone is taken over; return it
    (a path) and give it to `unlock`."""
    path, last, token = os.path.join(folder, LOCK), None, uuid.uuid4().hex
    for _ in range(LOCK_TRIES):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError as error:
            if not lock_busy(error):
                raise
            last = error
            take_over(path)
            time.sleep(0.05)
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(f"{token} {os.getpid()}")
        held = Held(path)
        held.token, held.stop = token, threading.Event()
        threading.Thread(target=keep_fresh, args=(held, held.stop), daemon=True).start()
        return held
    raise Failed(lock_message(path, last, f"another reservation holds {path}; remove it if no run is reserving a "
                                          "number"))


def unlock(lock):
    """Let go of a reservation lock: remove the file only when it still holds this holder's token (a lock taken over
    after this holder stalled belongs to its new holder)."""
    if getattr(lock, "stop", None) is not None:
        lock.stop.set()
    if holds(lock) if isinstance(lock, Held) else True:
        remove_lock(lock)


def remove_lock(path):
    """Remove a lock file that may be gone already. Windows refuses while a waiter has it open to read its holder, so a
    refusal is tried again, for 2 seconds in all; the last one is raised."""
    for _ in range(RELEASE_TRIES):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            time.sleep(0.02)
    os.remove(path)
