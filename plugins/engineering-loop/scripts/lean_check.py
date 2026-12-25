"""The check of a lean run, in a process of its own: it outlives the shell call that started it.

One run folder has at most one check at a time. `check(ctx)` starts or finds it and waits a while; the process takes
the facts, records them and ends. A file lock it holds for its whole life says whether it is still at work."""
import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

import lean_facts_tree
import lean_kept
import lean_open
import lean_points_text
import lean_wish
from gate_base import git
from lean_end_read import own_paths
from loop_md import console_replace, read_text, stop, write_atomic
from process_start import start_time

WAIT = 500  # seconds one call waits at most: a client's shell call ends after ten minutes
WAIT_ENV = "ENGINEERING_LOOP_CHECK_WAIT"  # may only shorten the wait
START = 60  # seconds the new process has to take its lock
LONGEST = 3000  # seconds after which a check that hangs ends itself
RUNS = 2  # a check that ends without a result is started once more


def at(ctx, name):
    """Return a file of the check, in the run folder."""
    return os.path.join(ctx.run, "check." + name)


def try_lock(path):
    """Return the held lock of a file, or None when another process holds it."""
    handle = open(path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def running(ctx):
    """Say whether a check of this run is at work."""
    lock = try_lock(at(ctx, "alive"))
    if lock:
        lock.close()
    return not lock


def key(ctx):
    """Return what a check is for: the work tree as it stands and this writing of shown.md."""
    seen = hashlib.sha256(git(ctx.repo, "rev-parse", "HEAD").encode())
    for name in sorted(lean_facts_tree.taken(ctx.repo, ctx.run)[0]):
        path = os.path.join(ctx.repo, name)
        seen.update(name.encode("utf-8", "surrogateescape") + b"\0")
        if os.path.islink(path):
            seen.update(os.readlink(path).encode("utf-8", "surrogateescape"))
        elif os.path.isfile(path):
            with open(path, "rb") as handle:
                seen.update(f"{os.stat(path).st_mode} ".encode() + hashlib.sha256(handle.read()).digest())
    if os.path.isfile(ctx.settings):  # settings the person took anew are a new check, but for white space at line ends
        seen.update("\n".join(line.rstrip() for line in read_text(ctx.settings).splitlines()).encode("utf-8"))
    points = os.path.join(ctx.run, "points.md")
    if os.path.isfile(points):  # new points are a new check, whatever the tree
        seen.update(read_text(points).encode("utf-8"))
    shown = os.path.join(ctx.run, "shown.md")
    if os.path.isfile(shown):
        seen.update(f"{os.stat(shown).st_mtime_ns} {read_text(shown)}".encode("utf-8"))
    return seen.hexdigest()


def job(ctx):
    """Return what was last started: {key, pid, at, runs}, else {}."""
    try:
        with open(at(ctx, "json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def recorded(ctx, wanted):
    """Return the recorded facts when they are those of this key, else None."""
    import lean_record
    facts = lean_record.get(ctx.spec, "facts")
    return facts if facts and facts.get("checked") == wanted else None


def spawn(argv, cwd, log):
    """Start a process that lives on when this one and its shell are gone."""
    with open(log, "wb") as out:
        options = {"cwd": cwd, "stdin": subprocess.DEVNULL, "stdout": out, "stderr": out, "close_fds": True}
        if os.name != "nt":
            return subprocess.Popen(argv, start_new_session=True, **options)
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
        except OSError:  # a job that lets nothing leave it
            return subprocess.Popen(argv, creationflags=flags, **options)


def start(ctx, wanted, runs):
    """Start a check and return once it holds its lock, so no second call can take it for dead."""
    for name in ("ready", "said"):
        with contextlib.suppress(OSError):
            os.remove(at(ctx, name))
    write_atomic(at(ctx, "json"), json.dumps({"key": wanted, "at": time.time(), "runs": runs, "pid": 0}))
    script = lean_open.shown(lean_open.SCRIPTS, "lean_check.py")
    process = spawn([sys.executable, script, ctx.repo, wanted], ctx.repo, at(ctx, "log"))
    until = time.monotonic() + START
    while not os.path.exists(at(ctx, "ready")) and process.poll() is None and time.monotonic() < until:
        time.sleep(0.05)


def last_lines(path, most):
    """Return the last lines of a file, joined, or ''."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return " | ".join([line.strip() for line in handle if line.strip()][-most:])
    except OSError:
        return ""


def ensure(ctx, wanted):
    """Return (state, note): `done`, `running` or `failed`; starts a check when none is at work and none is done."""
    mutex = try_lock(at(ctx, "mutex"))
    while not mutex:
        time.sleep(0.1)
        mutex = try_lock(at(ctx, "mutex"))
    with mutex:
        if running(ctx):
            return "running", ""
        if recorded(ctx, wanted):
            return "done", ""
        last = job(ctx)
        note, runs = "", 1
        if last.get("stale"):
            note = "The tree changed while it was checked, so that result does not count; checking it anew."
        elif last.get("key") == wanted:
            if last["runs"] >= RUNS:
                return "failed", last_lines(at(ctx, "log"), 2)
            note, runs = "The check ended without a result; started once more.", last["runs"] + 1
        start(ctx, wanted, runs)
        return "running", note


def check(ctx):
    """Return (facts, state, note, seconds, said): the facts when they are there within the wait, else None."""
    wait = min(WAIT, float(os.environ.get(WAIT_ENV) or WAIT))
    began, notes = time.monotonic(), []
    while True:
        wanted = key(ctx)
        state, note = ensure(ctx, wanted)
        notes += [note] if note else []
        if state != "running":
            break
        while running(ctx) and time.monotonic() - began < wait:
            time.sleep(0.1)
        if time.monotonic() - began >= wait:
            break
    facts = recorded(ctx, wanted) if state != "failed" and not running(ctx) else None
    seconds = int(time.time() - job(ctx).get("at", time.time()))
    said = last_lines(at(ctx, "said"), 3) if state != "failed" else note
    return facts, state, " ".join(dict.fromkeys(notes)), seconds, said


def take(ctx, wanted):
    """Take the facts and record them, unless the tree changed meanwhile."""
    import lean_facts
    import lean_record

    def said(text):
        with open(at(ctx, "said"), "a", encoding="utf-8") as handle:
            handle.write(" ".join(str(text).split()) + "\n")

    ctx.earlier = lean_record.get(ctx.spec, "facts")
    by = read_text(ctx.settings) if os.path.isfile(ctx.settings) else None
    facts = lean_facts.take(ctx, said=said)
    if by is not None and (not os.path.isfile(ctx.settings) or read_text(ctx.settings) != by):
        stop("the settings this check goes by were changed while the tests ran, so its result does not count")
    if key(ctx) != wanted:
        write_atomic(at(ctx, "json"), json.dumps({**job(ctx), "stale": True}))
        return
    left = lean_kept.plain(lean_facts_tree.taken(ctx.repo, ctx.run)[1])
    import lean_limits
    if lean_limits.stop(ctx.spec) != "no commit":  # nothing is in a commit then
        facts["from_before"] = lean_kept.held_before(ctx.spec, ctx.repo, facts["files"]["changed"])
    facts["left_as_is"] = left
    held = lean_record.get(ctx.spec, "points") or {}
    shown = os.path.join(ctx.run, "shown.md")
    built = lean_points_text.assumed_by_builder(read_text(shown)) if os.path.isfile(shown) else []
    if built:  # what it says now, at its end: a choice noted before the work may have been changed since
        facts["assumed"] = [own_paths(ctx, one) for one in dict.fromkeys(built)]
    for name in ("background", "unheld", "lifted"):  # said at the end, so that nothing hides there
        if held.get(name):
            facts[name] = held[name]
    if wishes := lean_record.get(ctx.spec, "wishes"):  # every change of the points is said too
        facts["rewished"] = lean_wish.changes([wish["points"] for wish in wishes] + [held["points"]])
    lean_record.put(ctx.spec, "facts", {**facts, "checked": wanted})


def main(argv=None):
    """Run as the check's own process: hold the lock, take the facts, end."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", help="the production repo")
    parser.add_argument("key", help="what the check is for")
    args = parser.parse_args(argv)
    console_replace()
    ctx = lean_open.load(args.repo)
    lock = try_lock(at(ctx, "alive"))
    if not lock:
        return 1
    with lock:
        mine = {"pid": os.getpid(), "start": start_time(os.getpid())}  # who to stop, if the run is dropped
        write_atomic(at(ctx, "json"), json.dumps({**job(ctx), **mine}))
        write_atomic(at(ctx, "ready"), args.key)
        watchdog = threading.Timer(LONGEST, os._exit, (2,))
        watchdog.daemon = True
        watchdog.start()
        take(ctx, args.key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
