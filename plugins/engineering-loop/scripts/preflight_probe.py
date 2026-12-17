"""Preflight's probe helpers: the probe clone, the commands a session needs, its limits and a writable probe."""
import errno
import math
import os
import uuid

import loop_paths
import project_run
from preflight_base import CouldNot


PROBE_BRANCH = "loop/000-preflight-probe"
DUMMY_PUSH = "https://127.0.0.1:9/unreachable.git"
NEEDED = (("git add",), ("git commit",), ("git checkout", "git switch"), ("git fetch",), ("git push",),
          ("git rev-parse",))


def run_is_live():
    """Say whether a driver, a run or an item session is live in the loop home (any project: the plugin is shared)."""
    run_dir = os.path.join(loop_paths.home(), "project-run")
    try:
        names = os.listdir(run_dir)
    except OSError:
        return False
    ends = (".lock", ".state.json", "-sessions")
    for key in sorted({name[:-len(end)] for name in names for end in ends if name.endswith(end)}):
        held = project_run.read_json(os.path.join(run_dir, key + ".lock")) or {}
        ctx = {"state": os.path.join(run_dir, key + ".state.json"),
               "sessions_dir": os.path.join(run_dir, key + "-sessions")}
        if (held.get("pid") and project_run.holder_alive(held)) or project_run.marked_runs(ctx):
            return True
    return False


def probe_writable(folder, pinned=False):
    """Create one uniquely named file in a folder and remove it; return writable, not writable (<errno name>) or
    unmeasured (<why>). Never opens an existing file: O_EXCL, and the name is unused. A pinned folder (the plugin
    directory) is not written while a run is live: a probe file there would change the pin a live run checks."""
    if not os.path.isdir(folder):
        return "unmeasured (folder does not exist)"
    if pinned and run_is_live():
        return "unmeasured (a run is live: a probe file would change the plugin pin)"
    path = os.path.join(folder, f".preflight-probe-{os.getpid()}-{uuid.uuid4().hex}")
    try:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError as error:
        return f"not writable ({errno.errorcode.get(error.errno, 'OSError')})"
    try:
        os.unlink(path)
    except OSError as error:
        pin = "; the plugin pin will no longer match until it is deleted" if pinned else ""
        return f"writable (probe file {path} not removed: {errno.errorcode.get(error.errno, 'OSError')}{pin})"
    return "writable"


def probe_clone(root, where):
    """Make a bare-bones clone of the production repo on a loop branch, with the same origin; return its path."""
    clone = os.path.join(where, "clone")
    loop_paths.trust_local(root)  # the repo under check: its local path is the driver's own
    done = loop_paths.run_in(where, ["clone", "-q", "--shared", "--no-checkout", root, clone], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", check=False, timeout=300)
    if done.returncode != 0:
        raise CouldNot("could not make a probe clone for the agent check")
    origin = loop_paths.git(root, "remote", "get-url", "origin")
    steps = ([["remote", "set-url", "origin", origin]] if origin else []) + [
        ["remote", "set-url", "--push", "origin", DUMMY_PUSH], ["symbolic-ref", "HEAD", f"refs/heads/{PROBE_BRANCH}"]]
    for step in steps:
        loop_paths.run_in(clone, step, capture_output=True, check=True, timeout=60)
    return clone


def missing_commands(allowed):
    """Return the git commands an item session needs and the allowed list lacks (the driver adds the plugin scripts)."""
    def covers(need):
        """Say whether an allowed prefix is the command or a longer form of it."""
        return any(entry == need or entry.startswith(need + " ") for entry in allowed)

    lacking = [" or ".join(need) for need in NEEDED if not any(covers(one) for one in need)]
    return lacking


class CannotAfford(Exception):
    """The project's dollars cannot pay for the probe session; the check says so, and no hook is blamed."""


def probe_limits(ctx, found):
    """Return the probe's per-session limits: an item session's, its dollars capped by what is left of the project's.

    What is left is the project cap, or less when the driver says less is left (it can only narrow, never widen).
    """
    limits = dict(found["session_limits"])  # with --agent-command any limit, the project cap's too, is refused
    left = found.get("usd_cap")
    named = os.environ.get(project_run.PROBE_USD)
    if named is not None:
        try:
            value = float(named)
        except ValueError:
            value = math.nan
        if not math.isfinite(value) or value <= 0:
            raise project_run.Refused(f"the driver passed {project_run.PROBE_USD}={named!r}, not a positive amount")
        left = value if left is None else min(left, value)
    if left is not None and left < project_run.MIN_USD:
        cap = found.get("usd_cap")
        used = f" ({cap - left:g} of {cap:g} usd used by earlier sessions and probes)" if cap is not None else ""
        raise CannotAfford(f"the project's dollars are spent{used}: {left:g} usd is left, less than the "
                           f"{project_run.MIN_USD:g} usd the agent check needs to start a session")
    limits["usd"] = project_run.capped_usd(limits["usd"], left)
    return limits
