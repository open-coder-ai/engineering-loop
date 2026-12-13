"""Check what the driver acts on against what it holds itself: the delivered tip, the plugin, its anchors, processes."""
import ctypes
import hashlib
import os
import subprocess

from project_trust_anchor import (  # noqa: F401
    anchor_of,
    anchor_problem,
    derived_streak,
    ended_key,
    ended_ok,
)
from project_trust_lock import (  # noqa: F401
    agent_approved,
    chains,
    first_lock_hashes,
    lock_park,
    reviewed_at_merge,
)
from project_trust_sweep import (  # noqa: F401
    ADOPTED,
    UNPARSED,
    adopt_orphans,
    descendants,
    kill_round,
    processes,
    release_orphans,
    stat_fields,
    sweep_orphans,
)

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIPPED = ("__pycache__", ".pytest_cache")
NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it can never exist
NO_CACHE = {"PYTHONPYCACHEPREFIX": NOWHERE, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}  # for children
PYTHON_FLAGS = ("-S", "-B", "-X", f"pycache_prefix={NOWHERE}", "-E", "-s")  # no site, user site, cache or PYTHON* vars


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
    """Return the final record's finding for each project branch range that no item delivered; accept: the command.

    A folder-mode entry (to "live") names staging edits: accept snapshots them into the chain, so an entry is never
    removed by hand.
    """
    found = []
    for one in status.get("outside") or []:
        if one.get("to") == "live":
            paths = ", ".join(str(path) for path in (one.get("paths") or [])[:10])
            found.append(f"{status.get('branch')} holds staging edits no item delivered ({paths}): none of the "
                         "driver's checks ran on them. A person reads them, then runs "
                         f"{accept}, which snapshots staging into the chain; do not remove the entry from "
                         "\"outside\" by hand.")
            continue
        found.append(f"{status.get('branch')} holds commits no item delivered ({one.get('from', '')[:12]}.."
                     f"{one.get('to', '')[:12]}): none of the driver's checks ran on them. A person reads them, "
                     f"then removes the range from \"outside\" in status.json and runs {accept}.")
    return found
