"""Find and end the processes left under the driver: /proc reading, the child subreaper and the sweep."""
import contextlib
import ctypes
import errno
import glob
import os
import signal
import sys
import time

SUBREAPER, ADOPTED = 36, {"on": False}  # PR_SET_CHILD_SUBREAPER: the driver's orphans become its children
QUIET, SETTLE, QUICK = 0.5, 10.0, 3  # quiet seconds after a kill; seconds before giving up; empty looks to pass
UNPARSED = -2  # the parent and group of a process whose stat cannot be parsed


def stat_fields(pid):
    """Return the fields after the name in /proc/<pid>/stat, None when it is gone, [] when it cannot be read or parsed.

    It is read as bytes and split on the last b")": a process name may hold any byte, a ")" or a space.
    """
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            data = handle.read()
    except OSError as error:
        return None if error.errno in (errno.ENOENT, errno.ESRCH) else []  # gone, or there but unreadable
    if not data:
        return None  # it ended while it was read
    _, sep, tail = data.rpartition(b")")
    fields = tail.split() if sep else []
    return [field.decode("ascii", "replace") for field in fields] if len(fields) > 19 else []


def adopt_orphans():
    """On Linux, become the child subreaper, so a process that leaves its session's group stays the driver's own.

    Best-effort and Linux only: elsewhere this does nothing and returns False, so the sweep that ends what an item
    left running does not run (Windows ends the step's processes with a job object; on macOS they survive).
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        ADOPTED["on"] = libc.prctl(SUBREAPER, 1, 0, 0, 0) == 0
    except (OSError, AttributeError, TypeError):
        ADOPTED["on"] = False
    return ADOPTED["on"]


def release_orphans():
    """Stop being the child subreaper (the driver command has ended)."""
    if ADOPTED["on"]:
        with contextlib.suppress(OSError, AttributeError, TypeError):
            ctypes.CDLL(None, use_errno=True).prctl(SUBREAPER, 0, 0, 0, 0)
    ADOPTED["on"] = False


def processes():
    """Return {pid: (parent, group, state)} for every process, read from /proc."""
    found, foreign = {}, []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        fields = stat_fields(name)
        if fields is None:
            continue  # gone
        try:
            found[int(name)] = (int(fields[1]), int(fields[2]), fields[0])
        except (IndexError, ValueError):
            if not fields and not ours(name):
                foreign.append(int(name))  # unreadable and another user's: judged below, once the tree is known
                continue
            found[int(name)] = (UNPARSED, UNPARSED, "?")  # counted as alive: the sweep cannot settle past it
    ADOPTED["skipped"] = [pid for pid in foreign if not in_tree(pid, found)]  # kept for the report of the sweep
    for pid in set(foreign) - set(ADOPTED["skipped"]):
        found[pid] = (UNPARSED, UNPARSED, "?")  # in the driver's own tree, whoever it became: counted as alive
    return found


def ours(name):
    """Return False only when /proc/<pid> shows a user other than this one's; an owner that cannot be read is ours."""
    try:
        return os.stat(f"/proc/{name}").st_uid == os.getuid()
    except (OSError, AttributeError):
        return True  # cannot tell: fail closed


def in_tree(pid, table):
    """Return True when the kernel lists pid as a child of the driver or of a process under it, or cannot say.

    Without the driver's own child lists (a kernel built without CONFIG_PROC_CHILDREN) it cannot say: True."""
    if not glob.glob(f"/proc/{os.getpid()}/task/*/children"):
        return True
    for root in [os.getpid(), *descendants(os.getpid(), table)]:
        try:
            for path in glob.glob(f"/proc/{root}/task/*/children"):
                with open(path, encoding="ascii") as handle:
                    if str(pid) in handle.read().split():
                        return True
        except OSError:
            return True  # a child list that cannot be read: cannot tell, so fail closed
    return False


def descendants(root, table):
    """Return the pids under root in a process table."""
    found, todo = [], [root]
    while todo:
        parent = todo.pop()
        children = [pid for pid, row in table.items() if row[0] == parent]
        found += children
        todo += children
    return found


def kill_round(groups, own):
    """Kill every process under the driver and every group one of them was seen in; reap; return whether any lived."""
    table = processes()
    under = descendants(os.getpid(), table)
    groups.update(table[pid][1] for pid in under if table[pid][1] > 1 and table[pid][1] not in own)
    live = [pid for pid in under if table[pid][2] != "Z"]
    unknown = any(row[0] == UNPARSED for row in table.values())  # never killed: it may not be the driver's
    for group in list(groups):
        try:
            os.killpg(group, signal.SIGKILL)  # the whole group at once: a member that forks and exits is in it too
        except OSError:
            groups.discard(group)
    for pid in live:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    for pid in under:
        with contextlib.suppress(OSError):
            os.waitpid(pid, os.WNOHANG)
    return bool(live or groups or unknown)


def sweep_orphans():
    """End every process left under the driver once a child's group is ended; return False if it never settles.

    As the child subreaper the driver gets every orphan: it kills what is under it and every group one of those was
    in, reaps, and repeats. Nothing found in QUICK looks returns at once; after a kill it waits for QUIET seconds with
    nothing alive, or gives up after SETTLE (ADOPTED["unsettled"]; the driver stops). Nothing unless adopted; a process
    started outside the tree (at, cron, systemd-run, a service) is not under the driver. A process of another user
    that /proc will not show and that is in no child list of the driver's tree is left alone, and named on stderr.
    """
    if not ADOPTED["on"]:
        return True
    try:
        return sweep_rounds()
    finally:
        if ADOPTED.get("skipped"):
            shown = ", ".join(str(pid) for pid in ADOPTED["skipped"][:5])
            print(f"sweep: left {len(ADOPTED['skipped'])} process(es) of another user alone: /proc does not show "
                  f"them and the driver's tree does not hold them (pid {shown})", file=sys.stderr)


def sweep_rounds():
    """Kill and reap, round after round, as sweep_orphans says; return False if it never settles."""
    own, groups = {os.getpgrp(), os.getsid(0)}, set()
    begun, quiet, killed, empty = time.monotonic(), None, False, 0
    while True:
        lived, now = kill_round(groups, own), time.monotonic()
        killed, empty = killed or lived, 0 if lived else empty + 1
        if not killed and empty >= QUICK:
            return True
        quiet = None if lived else quiet or now
        if quiet is not None and now - quiet >= QUIET:
            return True
        if now - begun >= SETTLE:
            ADOPTED["unsettled"] = f"processes were still starting under the driver after {SETTLE:g} seconds"
            return False
        time.sleep(0.005)
