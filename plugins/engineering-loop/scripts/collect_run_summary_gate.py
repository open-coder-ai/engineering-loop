"""The gate's own refusal count, read from its record (hook-seen.json), for the run summary's Gate refusals line."""
import json
import os

import gate_seen
import loop_paths
from loop_md import read_text

LINE = "- Gate refusals:"


def gate_counts(repo):
    """Return {rule id: count} summed over the sessions the gate kept for the repo's production root, or None when
    the gate has no record of the repo (no file, no entry, a record it cannot read, or no repo)."""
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
        denies = held.get(gate_seen.DENIES) if isinstance(held, dict) else None
        for rule, count in (denies.items() if isinstance(denies, dict) else ()):
            if isinstance(rule, str) and type(count) is int and count > 0:
                found[rule] = found.get(rule, 0) + count
    return found


def gate_line(repo):
    """Return the Gate refusals line: the total and each rule id's count, as the gate recorded them, else unmeasured."""
    found = gate_counts(repo)
    if found is None:
        return f"{LINE} unmeasured (the gate kept no record for this repo)"
    shown = ", ".join(f"{rule} ×{count}" for rule, count in sorted(found.items(), key=lambda one: (-one[1], one[0])))
    return f"{LINE} {sum(found.values())}" + (f" ({shown})" if shown else "") + " · from the gate's own record"
