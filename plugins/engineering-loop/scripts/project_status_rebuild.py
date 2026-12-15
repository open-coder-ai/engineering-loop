"""Rebuild what status.json and status.md show about each item from the records on disk, on every save.

The records are the spec (or feature) folder, its verify.md, its run-log.jsonl and the item's branch: the driver's own
fields can lag them (an item run outside the driver, a run log written after the last save). The driver's states, its
elapsed time and every limit stay as the driver set them; this adds what the records say, beside them.
"""
import contextlib
import datetime
import json
import os
import re

import loop_paths
from project_run_base import layout2, read, spec_dir

VERIFY_COUNTS = re.compile(r"Requirements:\s*(\d+)\s*·\s*Pass:\s*(\d+)\s*·\s*Fail:\s*(\d+)")
RETRIES = 2  # the most times one item may be retried (project_step.py retry)
RECORDED = ("verified", "on_branch", "logged_seconds", "logged_tokens")


def agent_runs(spec):
    """Return how many agent runs the spec folder's run log says (self-reported: shown, never a limit)."""
    return sum(event.get("kind") == "agent" for event in events_of(spec)) if spec else 0


def folder_of(ctx, name, entry):
    """Return the item's spec folder when its records are there: the entry's own, a layout-2 feature's, a numbered one
    whose item.json names the item (the last), else None."""
    if entry.get("spec") and os.path.isdir(spec_dir(ctx, entry["spec"])):
        return spec_dir(ctx, entry["spec"])
    if layout2(ctx):
        path = spec_dir(ctx, name)
        return path if os.path.isdir(path) else None
    found = None
    for _, folder in loop_paths.numbered(ctx["folder"]) if os.path.isdir(ctx.get("folder") or "") else []:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            with open(os.path.join(ctx["folder"], folder, "item.json"), encoding="utf-8") as handle:
                found = folder if json.load(handle).get("item") == name else found
    return os.path.join(ctx["folder"], found) if found else None


def verified_of(folder):
    """Return 'pass/requirements' (22/22) from the verify record's counts line, None when it has none."""
    match = VERIFY_COUNTS.search(read(os.path.join(folder, "verify.md")) or "")
    return f"{match.group(2)}/{match.group(1)}" if match else None


def events_of(folder):
    """Return the run log's events as dicts; a line that is not one is skipped."""
    found = []
    for line in (read(os.path.join(folder, ".run", "run-log.jsonl")) or "").splitlines():
        with contextlib.suppress(ValueError):
            event = json.loads(line)
            if isinstance(event, dict):
                found.append(event)
    return found


def span_of(events):
    """Return the seconds from the first to the last timed event, 0 when fewer than two have a time."""
    times = []
    for event in events:
        with contextlib.suppress(ValueError, TypeError, AttributeError, KeyError):
            times.append(datetime.datetime.fromisoformat(str(event["time"]).replace("Z", "+00:00")))
    return int((max(times) - min(times)).total_seconds()) if len(times) > 1 else 0


def on_branch(ctx, status, name):
    """Say whether the item's pushed branch is part of the project branch, by the refs this clone already has."""
    if ctx.get("folder_mode") or not ctx.get("production") or not status.get("branch"):
        return False
    import project_run as run
    repo = ctx["production"]
    found = run.run_git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/loop/{name}")
    return found[0] == 0 and run.run_git(repo, "merge-base", "--is-ancestor", found[1],
                                         f"refs/remotes/origin/{status['branch']}")[0] == 0


def rebuild(ctx, status):
    """Set an item's spec, agent runs, `verified`, `on_branch`, `logged_seconds` and `logged_tokens` from its records;
    an item whose folder holds no run record yet is left as it is."""
    for name, entry in status["items"].items():
        try:
            folder = folder_of(ctx, name, entry)
        except KeyError:  # a context with no project folder has no records to read
            folder = None
        if folder is None:
            continue
        events = events_of(folder)
        verified = verified_of(folder)
        if not (events or verified or os.path.exists(os.path.join(folder, "result.json"))):
            continue
        entry["spec"] = entry.get("spec") or os.path.basename(folder)
        entry["agent_runs"] = sum(event.get("kind") == "agent" for event in events)
        for key, value in (("verified", verified), ("logged_seconds", span_of(events) or None),
                           ("logged_tokens", sum(event["tokens"] for event in events
                                                 if type(event.get("tokens")) is int and event["tokens"] > 0) or None)):
            entry.pop(key, None)
            if value:
                entry[key] = value
        entry.pop("on_branch", None)
        if entry["state"] != "merged" and verified and on_branch(ctx, status, name):
            entry["on_branch"] = True
    status["totals"]["logged_tokens"] = sum(entry.get("logged_tokens") or 0 for entry in status["items"].values())


def state_cell(entry):
    """Return the state as status.md shows it: with what the records add (verified, on the branch) when not merged."""
    notes = []
    if entry.get("verified") and entry["state"] != "merged":
        notes.append(f"verified {entry['verified']}")
    if entry.get("on_branch"):
        notes.append("its branch is on the project branch")
    return entry["state"] + (f" ({', '.join(notes)})" if notes else "")


def seconds_text(seconds):
    """Return seconds as 1h02m or 12m30s."""
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m{rest:02d}s"


def section_lines(status):
    """Return the lines of what the records say per item (logged time and tokens), blank when none do."""
    rows = []
    for name, entry in status["items"].items():
        said = []  # the agent runs are in the table's own column
        if entry.get("logged_seconds"):
            said.append(f"{seconds_text(entry['logged_seconds'])} in the run log")
        if entry.get("logged_tokens"):
            said.append(f"{entry['logged_tokens']} tokens the agents reported")
        if said:
            rows.append(f"- {name}: " + ", ".join(said))
    return ["", "From the records (run log and verify record, rebuilt on every write):", *rows] if rows else []


def session_lines(status):
    """Return the 'Session running' lines of status.md: one for each live session (parallel features each have one,
    kept on their run), else the one the status holds. A single session's line has no feature name."""
    found = [(name, one["session"]) for name, one in sorted((status.get("runs") or {}).items())
             if isinstance(one, dict) and isinstance(one.get("session"), dict)]
    held = status.get("session")
    if isinstance(held, dict):  # the status's own copy is the fresher one for its process
        found = [(name, held if held.get("pid") == one.get("pid") else one) for name, one in found]
        found += [(None, held)] * all(held.get("pid") != one.get("pid") for _, one in found)
    lines = []
    for name, one in found:
        who = f" ({name})" if name and len(found) > 1 else ""
        lines += ["", f"Session running ({one.get('permissions', 'strict')}){who}: process {one.get('pid')} since "
                     f"{one.get('started_at')}, last heartbeat {one.get('heartbeat_at') or 'none yet'}, "
                     f"last progress {one.get('progress_at') or 'none yet'}"]
    return lines


def reason_cell(entry):
    """Return the Reason cell: the item's reason, and for a retried item 'retry N/2' with the failures it came from."""
    count = entry.get("retries") or 0
    if not count:
        return entry["reason"]
    earlier = entry.get("failures") or ([entry["last_failure"]] if entry.get("last_failure") else [])
    shown = " / ".join(str(one)[:160] for one in earlier)
    note = f"retry {count}/{RETRIES}" + (f": earlier {shown}" if shown else "")
    return f"{note}; now: {entry['reason']}" if entry["reason"] else note
