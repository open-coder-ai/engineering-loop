"""Check what the driver acts on against what it holds itself: the delivered tip, the plugin, its anchors, processes."""
import contextlib
import ctypes
import errno
import hashlib
import json
import os
import signal
import subprocess
import sys
import time

import check_tests_locked

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIPPED = ("__pycache__", ".pytest_cache")
SUBREAPER, ADOPTED = 36, {"on": False}  # PR_SET_CHILD_SUBREAPER: the driver's orphans become its children
QUIET, SETTLE, QUICK = 0.5, 10.0, 3  # quiet seconds after a kill; seconds before giving up; empty looks to pass
ANCHORED = ("sessions", "usd")
EXACT = ("plugin_sha256", "delivered_tip", "outside", "items", "started_at", "streak", "ended", "closed", "shipped",
         "approvals")
LAYOUT_2 = ("ended", "closed", "shipped")  # the keys only a layout-2 split's status holds
ITEM_FACTS = ("state", "commit", "base", "lock_pending")  # each item's, in the anchor
UNPARSED = -2  # the parent and group of a process whose stat cannot be parsed
NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it can never exist
NO_CACHE = {"PYTHONPYCACHEPREFIX": NOWHERE, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}  # for children
PYTHON_FLAGS = ("-S", "-B", "-X", f"pycache_prefix={NOWHERE}", "-E", "-s")  # no site, user site, cache or PYTHON* vars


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


def proc_start(pid):
    """Return a process's start time from /proc (Linux), or None."""
    fields = stat_fields(pid)
    return fields[19] if fields else None


def windows_start(pid):
    """Return a process's creation time from GetProcessTimes (Windows), or None."""
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        times = [ctypes.c_uint64() for _ in range(4)]
        try:
            ok = kernel.GetProcessTimes(ctypes.c_void_p(handle), *[ctypes.byref(value) for value in times])
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
        return str(times[0].value) if ok else None
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def ps_start(pid):
    """Return a process's start time from ps (macOS and other POSIX systems), or None."""
    try:
        done = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return " ".join(done.stdout.split()) or None


def start_time(pid):
    """Return a process's start time as text on Linux, Windows and macOS, or None when it cannot be read."""
    return proc_start(pid) or (windows_start(pid) if os.name == "nt" else ps_start(pid))


def same_process(pid, recorded, alive):
    """Say whether pid is still the process that was recorded: alive, and the same start time when both are known.

    Best-effort: when either start time is unknown (a platform with no /proc, ps or Windows reading, or a record made
    without one) a live pid is taken to be the recorded process, so a reused pid can pass for it.
    """
    if not alive(pid):
        return False
    seen = start_time(pid)
    return not (seen and recorded and seen != recorded)


def plugin_files(root):
    """Return every file of the plugin by its path inside root, caches left out."""
    found = []
    for folder, names, files in os.walk(root):
        names[:] = sorted(name for name in names if name not in SKIPPED)
        found += [os.path.join(folder, name) for name in files if not name.endswith((".pyc", ".pyo"))]
    return sorted(found)


def plugin_hashes(root=None):
    """Return {path inside the plugin: sha256} for every file of the plugin the driver runs."""
    root = root or PLUGIN
    found = {}
    for path in plugin_files(root):
        with open(path, "rb") as handle:
            found[os.path.relpath(path, root).replace(os.sep, "/")] = hashlib.sha256(handle.read()).hexdigest()
    return found


def plugin_digest(root=None, hashes=None):
    """Return one sha256 over every file of the plugin the driver runs: scripts, packs, hooks, skills."""
    hashes = plugin_hashes(root) if hashes is None else hashes
    return hashlib.sha256("\n".join(f"{name}\0{digest}" for name, digest in hashes.items()).encode("utf-8")).hexdigest()


def plugin_changes(before, now):
    """Return the plugin files added, removed or changed between two {path: sha256} maps, sorted."""
    return sorted(name for name in set(before) | set(now) if before.get(name) != now.get(name))


def plugin_problem(status, root=None):
    """Return why the plugin is not the one the project pinned, else None; a status with no pin is pinned now."""
    pinned = status.get("plugin_sha256")
    try:
        seen = plugin_digest(root)
    except OSError as error:
        return f"the plugin's files cannot be read to check them: {error}"
    if not pinned:
        status["plugin_sha256"] = seen  # a status made in this process; one read back with no pin is refused on load
        return None
    if seen == pinned:
        return None
    return (f"the plugin changed during the project (its files hash to {seen[:12]}, not {pinned[:12]}): a script, "
            "a guard pack or a skill the driver runs was edited")


def tip_problem(status, tip):
    """Return why the project branch tip is not the last commit the driver delivered, else None (or nothing kept)."""
    expected = status.get("delivered_tip")
    if not expected or tip == expected:
        return None
    return (f"project branch moved outside the driver: {status.get('branch')} is at {tip[:12]}, not at "
            f"{expected[:12]}, the last commit the driver delivered")


def note_outside(status, tip):
    """Record a range of the project branch the driver did not deliver, and follow the tip; return the note or None.

    The range stays in status["outside"], so the final record names it until a person has read it and removed it.
    """
    problem = tip_problem(status, tip)
    if not problem:
        return None
    status.setdefault("outside", []).append({"from": status["delivered_tip"], "to": tip})
    status["delivered_tip"] = tip
    return problem


def outside_problems(status, accept="project_run.py accept --repo PATH (the production repo)"):
    """Return the final record's finding for each project branch range that no item delivered; accept: the command."""
    return [f"{status.get('branch')} holds commits no item delivered ({one.get('from', '')[:12]}.."
            f"{one.get('to', '')[:12]}): none of the driver's checks ran on them. A person reads them, then removes "
            f"the range from \"outside\" in status.json and runs {accept}."
            for one in status.get("outside") or []]


def ended_ok(ended):
    """Say whether an `ended` list is well formed: a list of {feature, state, ended_at} with text in each."""
    keys = ("feature", "state", "ended_at")
    return isinstance(ended, list) and all(
        isinstance(one, dict) and all(isinstance(one.get(key), str) and one[key] for key in keys) for one in ended)


def ended_key(one):
    """Return how an ending sorts: by when it ended, then by feature and state, so no tie depends on position."""
    return one["ended_at"], one["feature"], one["state"]


def derived_streak(ended):
    """Return how many of the most recently ended features, in time order, all failed or parked; 0 for a merge last.

    The order is by end time, then name and state, so two processes that merge one list in either order read one streak.
    """
    count = 0
    for one in sorted(ended, key=ended_key, reverse=True):
        if one["state"] not in ("failed", "parked"):
            break
        count += 1
    return count


def anchor_of(status):
    """Return the facts the record keeps beside the hashes: the approval, the totals that only grow, the plugin pin,
    each item's state, commit, base and lock_pending, the delivered tip, the ranges outside, the start and streak
    (and, in layout 2, the ended list and the closed and shipped marks), and the approval chain."""
    totals = status.get("totals") or {}
    items = status.get("items") if isinstance(status.get("items"), dict) else {}
    return {"approval": status.get("approval"), **{name: totals.get(name) or 0 for name in ANCHORED},
            "plugin_sha256": status.get("plugin_sha256"), "delivered_tip": status.get("delivered_tip"),
            "outside": status.get("outside") or [], "started_at": totals.get("started_at"),
            "streak": status.get("streak"),  # layout 2 below: a hand edit cannot clear a close or drop a failure
            **{key: json.loads(json.dumps(status.get(key))) for key in LAYOUT_2},  # copies, not the status's own
            "approvals": json.loads(json.dumps(status.get("approvals"))),  # the chain: a hand-written one is refused
            "items": {name: [entry.get(key) for key in ITEM_FACTS] for name, entry in items.items()
                      if isinstance(entry, dict)}}


def anchor_problem(status, anchor):
    """Return why a status read back does not match the record the driver kept, else None.

    The approval must be the one recorded, and no total that only grows may be lower than recorded.
    """
    if not isinstance(anchor, dict):
        return "the driver's record holds no anchor for it"
    totals = status.get("totals") or {}
    if anchor.get("approval") != status.get("approval"):
        return "its approval hash is not the one the driver recorded"
    lower = [name for name in ANCHORED if (totals.get(name) or 0) < (anchor.get(name) or 0)]
    if lower:
        return f"its {', '.join(lower)} are lower than the driver recorded"
    if "ended" in status:  # layout 2: the streak is derived from the ended list, never a counter a hand edit sets
        if not ended_ok(status["ended"]) or status.get("streak") != derived_streak(status["ended"]):
            return "its streak is not the one its ended list gives"
    seen = anchor_of(status)
    differ = [name for name in EXACT if json.dumps(seen[name], sort_keys=True) != json.dumps(anchor.get(name),
                                                                                             sort_keys=True)]
    if differ:
        return f"its {', '.join(differ)} differ from what the driver recorded"
    return None


def first_lock_hashes(kept, spec, locks):
    """Add to kept[spec] each locked file's hash from the given item locks, oldest first, unless one is kept already.

    The first hash seen for a file is never replaced: it is what the item locked, whatever the specs repo shows later.
    """
    held = kept.setdefault(spec, {})
    for lock in locks:
        for task in lock["tasks"].values():
            for name, value in task["files"].items():
                held.setdefault(name, value)
    return kept


def agent_approved(name):
    """Say whether a change's approver is a reviewing agent check_tests_locked accepts, not a person and not nobody."""
    return bool(name) and check_tests_locked.approver(name) and not check_tests_locked.names_a_person(name)


def chains(changes):
    """Return {file: [the first change's from, then each to]}, in the order the lock records the changes."""
    found = {}
    for change in changes:
        found.setdefault(change["file"], [change["from"]]).append(change.get("to"))
    return found


def reviewed_at_merge(first, lock, committed=None):
    """Return the lock's changes when each is one the person reviews at merge instead of a park, else None.

    Each change keeps its test (a from and a to, never dropped), has a reason and is approved by a reviewing agent;
    each file's changes chain, pass through the hash the driver first recorded for it (and the hash the item first
    committed, when committed names one) and end at the hash the lock now holds. Owner decision 2026-12-03.
    """
    changes = (lock or {}).get("changes") or []
    if not changes or not all("to" in change and not change.get("dropped") and str(change.get("reason")).strip()
                               and agent_approved(change.get("approved_by")) for change in changes):
        return None
    held = check_tests_locked.locked_files(lock)
    for name, hashes in chains(changes).items():
        steps = [change for change in changes if change["file"] == name]
        linked = all(one["to"] == two["from"] for one, two in zip(steps, steps[1:]))
        seen = [value for value in ((committed or {}).get(name),) if value]
        if not linked or held.get(name) != hashes[-1] or first.get(name) not in hashes or \
                any(value not in hashes for value in seen):
            return None
    return [dict(change) for change in changes]


def lock_park(first, lock, accepted, digest, unlocked=(), rewritten=()):
    """Return why an item parks over its own tests lock, else None: a person must look before it is delivered.

    first is {file: the first hash the driver recorded}, lock the item lock as committed (None for none), accepted
    the lock hash a person accepted in status.json and digest the committed lock's hash. A change the lock records
    parks the item unless reviewed_at_merge lists it for the person at merge (an agent approved it, and its chain
    explains every hash), and so do a hash other than the first one recorded that no such change explains, a recorded
    file the lock no longer holds, a test file the item adds or changes that no lock holds (unlocked) and a locked
    hash that is not the file as the item first committed it (rewritten: names, or {name: that first hash}) that no
    such change explains, unless a person accepted exactly this lock.
    """
    if accepted and accepted == digest:
        return None
    found = []
    changes = (lock or {}).get("changes") or []
    firsts = rewritten if isinstance(rewritten, dict) else {}
    listed = reviewed_at_merge(first, lock, firsts) if changes else None
    explained = {change["file"] for change in listed or []}
    if changes and listed is None:
        who = sorted({change.get("approved_by") or "nobody" for change in changes})
        found.append(f"its tests lock records {len(changes)} change(s) to a locked test "
                     f"({', '.join(sorted({change['file'] for change in changes}))}; approved by {', '.join(who)})")
    held = {}
    for task in (lock or {}).get("tasks", {}).values():
        held.update(task["files"])
    moved = sorted(name for name, value in first.items()
                   if name in held and held[name] != value and name not in explained)
    gone = sorted(name for name in first if name not in held)
    rewritten = sorted(name for name in rewritten if not (name in explained and name in firsts))
    if moved:
        found.append(f"a locked test's hash is not the first one the driver recorded ({', '.join(moved)})")
    if gone:
        found.append(f"a test the driver recorded as locked is no longer in the lock ({', '.join(gone)})")
    if rewritten:
        found.append(f"a locked test's hash is not the file as the item first committed it ({', '.join(rewritten)})")
    if unlocked:
        found.append(f"it adds or changes test files no tests lock holds ({', '.join(sorted(unlocked))})")
    return "; ".join(found) or None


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
    found = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        fields = stat_fields(name)
        if fields is None:
            continue  # gone
        try:
            found[int(name)] = (int(fields[1]), int(fields[2]), fields[0])
        except (IndexError, ValueError):
            found[int(name)] = (UNPARSED, UNPARSED, "?")  # counted as alive: the sweep cannot settle past it
    return found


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
    started outside the tree (at, cron, systemd-run, a service) is not under the driver.
    """
    if not ADOPTED["on"]:
        return True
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
