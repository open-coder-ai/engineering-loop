"""The gate's own refusal count, read from its record (hook-seen.json), for the run summary's Gate refusals line."""
import json
import os

import gate_seen
import loop_paths
from loop_md import read_text

LINE = "- Gate refusals:"


def in_run(held, since):
    """Say whether a session of the gate's record belongs to the run that started at `since`: it made a call at or
    after that time. A session with no readable time cannot be tied to the run, so it is not counted."""
    try:
        return loop_paths.parse_utc(held["seen"]) >= loop_paths.parse_utc(since)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def gate_counts(repo, since):
    """Return {rule id: count} summed over the sessions the gate kept for the repo's production root that were active
    since the run started, or None when the gate has no record of the repo (no file, no entry, a record it cannot
    read, or no repo)."""
    try:
        root = loop_paths.production_root(repo)
        path = os.path.join(loop_paths.home(), "hook-seen.json")
        sessions = json.loads(read_text(path))["repos"][root]["sessions"] if root and os.path.isfile(path) else None
    except (SystemExit, OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(sessions, dict):
        return None
    found = {}
    for held in sessions.values():
        if not in_run(held, since):
            continue
        denies = held.get(gate_seen.DENIES) if isinstance(held, dict) else None
        for rule, count in (denies.items() if isinstance(denies, dict) else ()):
            if isinstance(rule, str) and type(count) is int and count > 0:
                found[rule] = found.get(rule, 0) + count
    return found


def gate_line(repo, since):
    """Return the Gate refusals line for the run that started at `since`: the total and each rule id's count, as the
    gate recorded them for sessions active in the run, else unmeasured."""
    if not since:
        return f"{LINE} unmeasured (the run log has no start time to tie the gate's sessions to this run)"
    found = gate_counts(repo, since)
    if found is None:
        return f"{LINE} unmeasured (the gate kept no record for this repo)"
    shown = ", ".join(f"{rule} ×{count}" for rule, count in sorted(found.items(), key=lambda one: (-one[1], one[0])))
    total = sum(found.values())
    if not total:
        return f"{LINE} 0 · from the gate's own record"
    # the gate keeps one count per session and no time for a refusal, so a session that began before the run is counted
    # whole: the total is a ceiling, not a count of this run's refusals
    return (f"{LINE} at most {total} ({shown}) · from the gate's own record; a session already running when the run "
            "began is counted whole")
