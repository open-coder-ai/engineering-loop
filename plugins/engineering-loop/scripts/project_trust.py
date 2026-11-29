"""Check what the driver acts on against what it holds itself: the delivered tip, the plugin, its anchors, processes."""
import contextlib
import ctypes
import hashlib
import os
import signal
import subprocess
import sys
import time

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIPPED = ("__pycache__", ".pytest_cache")
SUBREAPER, ADOPTED = 36, {"on": False}  # PR_SET_CHILD_SUBREAPER: the driver's orphans become its children
QUIET, SETTLE, QUICK = 0.5, 10.0, 3  # quiet seconds after a kill; seconds before giving up; empty looks to pass
ANCHORED = ("sessions", "usd")
NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it can never exist
NO_CACHE = {"PYTHONPYCACHEPREFIX": NOWHERE, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}  # for children
NO_REMOTE = os.path.join(os.path.abspath(__file__), "no-remote")  # where a test checkout's origin points: nowhere
CREDENTIAL_ENV = ("GIT_ASKPASS", "SSH_ASKPASS", "SSH_AUTH_SOCK", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN",
                  "GITHUB_ENTERPRISE_TOKEN", "GIT_CONFIG_PARAMETERS")  # never passed to the approved test commands
PYTHON_FLAGS = ("-S", "-B", "-X", f"pycache_prefix={NOWHERE}", "-E", "-s")  # no site, user site, cache or PYTHON* vars


def proc_start(pid):
    """Return a process's start time from /proc (Linux), or None."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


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
    """Say whether pid is still the process that was recorded: alive, and the same start time when both are known."""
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


def plugin_digest(root=None):
    """Return one sha256 over every file of the plugin the driver runs: scripts, packs, hooks, skills."""
    root = root or PLUGIN
    parts = []
    for path in plugin_files(root):
        with open(path, "rb") as handle:
            parts.append(os.path.relpath(path, root).replace(os.sep, "/") + "\0" + hashlib.sha256(
                handle.read()).hexdigest())
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def plugin_problem(status, root=None):
    """Return why the plugin is not the one the project pinned, else None; a status with no pin is pinned now."""
    pinned = status.get("plugin_sha256")
    try:
        seen = plugin_digest(root)
    except OSError as error:
        return f"the plugin's files cannot be read to check them: {error}"
    if not pinned:
        status["plugin_sha256"] = seen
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


def outside_problems(status):
    """Return the final record's finding for each project branch range that no item delivered."""
    return [f"{status.get('branch')} holds commits no item delivered ({one.get('from', '')[:12]}.."
            f"{one.get('to', '')[:12]}): none of the driver's checks ran on them. A person reads them, then removes "
            "the range from \"outside\" in status.json and runs project_run.py accept --repo <repo>."
            for one in status.get("outside") or []]


def anchor_of(status):
    """Return the facts the record keeps beside the hashes: the approval and the totals that only grow."""
    totals = status.get("totals") or {}
    return {"approval": status.get("approval"), **{name: totals.get(name) or 0 for name in ANCHORED}}


def anchor_problem(status, anchor):
    """Return why a status read back does not match the record the driver kept, else None.

    The approval must be the one recorded, and no total that only grows may be lower than recorded.
    """
    if not isinstance(anchor, dict):
        return None
    totals = status.get("totals") or {}
    if anchor.get("approval") != status.get("approval"):
        return "its approval hash is not the one the driver recorded"
    lower = [name for name in ANCHORED if (totals.get(name) or 0) < (anchor.get(name) or 0)]
    if lower:
        return f"its {', '.join(lower)} are lower than the driver recorded"
    return None


def adopt_orphans():
    """On Linux, become the child subreaper, so a process that leaves its session's group stays the driver's own."""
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
        try:
            with open(f"/proc/{name}/stat", encoding="utf-8") as handle:
                fields = handle.read().rsplit(")", 1)[1].split()
            found[int(name)] = (int(fields[1]), int(fields[2]), fields[0])
        except (OSError, IndexError, ValueError):
            continue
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
    return bool(live or groups)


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
