"""Let project steps run beside each other: the project lock around each write, and the status merged, never lost."""
import contextlib
import copy
import os
import time

import project_run as run
import project_trust

WAIT = 0.2  # seconds between two tries for the project lock
LIMIT = 4 * 3600  # a delivery holds the lock while its suite runs; a step waits this long, then refuses
RUNS = "runs"  # in status.json: the step process running each item, so a second run of it is refused


def install(ctx, own=()):
    """Make every write of this process take the project lock and merge the status on disk first (run.synced)."""
    ctx.update(sync=guard, sync_depth=0, sync_own=set(own), sync_base=None,
               writer={"pid": os.getpid(), "start": run.start_time(os.getpid())})


def hold(ctx):
    """Take the project lock, waiting while another live process holds it; refuse after LIMIT seconds.

    Every refusal of take_lock is tried again: a holder that let go between its refusal and a second look here
    would otherwise read as no holder at all, and a step would refuse on a lock that is free. A lock that names this
    very process was left by one of its own writes, cut off before it let go: it is this process's already, never
    waited on.
    """
    held = run.read_json(ctx["lock"]) or {}
    if held.get("pid") == os.getpid() and held.get("start") == run.start_time(os.getpid()):
        return None
    end = time.monotonic() + LIMIT
    while True:
        try:
            return run.take_lock(ctx)
        except run.Refused:  # held by a live process, or released since take_lock judged it: either way, again
            if time.monotonic() >= end:
                raise
        time.sleep(WAIT)


@contextlib.contextmanager
def guard(ctx, status):
    """Hold the project lock for one write: the hash record is read again from disk, the status merged into it."""
    if ctx["sync_depth"]:
        ctx["sync_depth"] += 1
        try:
            yield
        finally:
            ctx["sync_depth"] -= 1
        return
    hold(ctx)
    ctx["sync_depth"] = 1
    try:
        refresh(ctx, status)
        yield
        if status is not None:
            ctx["sync_base"] = copy.deepcopy(status)
    finally:
        ctx["sync_depth"] = 0
        run.drop_lock(ctx)


def refresh(ctx, status):
    """Judge the next write against the record on disk (another step may have written), and merge its status.

    Only a status a step wrote and recorded is adopted: one whose hash the record holds. Anything else was edited
    outside the steps; nothing of it is merged, and save's own check stops the project on it.
    """
    state = (run.read_json(ctx["state"]) or {}) if ctx.get("state") else {}
    count, mine = ctx.get("record_at") or (None, None)  # this step's own last write of the record: count and hash
    seq = state.get("seq") if isinstance(state.get("seq"), int) else -1
    if not ctx.get("sync_stop") and (
            ctx.get("written") is not None and state.get("by") == ctx["writer"] and state.get("files") != ctx["written"]
            or mine and run.sha256(ctx["state"]) != mine and (seq <= count or seq == count + 1
                                                              and state.get("prev") != mine)):
        raise changed(ctx, f"{run.RECORD} was changed outside the steps since this step last wrote it")
    ctx["written"] = None  # changed_state and record_state read the record on disk, not this process's copy
    ctx.pop("anchor", None)
    ctx.pop(run.ITEM_LOCKS, None)
    disk = run.read_json(ctx["status"])
    if status is None or ctx["sync_base"] is None or not isinstance(disk, dict):
        return  # nothing to merge; a status changed outside the steps is found by save's own check
    recorded = (state.get("files") or {}).get("status.json")
    if not isinstance(recorded, list) or run.sha256(ctx["status"]) not in recorded:
        return  # not a status a step wrote: adopt none of it, not even its counters
    pending = state.get("pending") if isinstance(state.get("pending"), dict) else {}  # a save cut off after the status
    problem = project_trust.anchor_problem(disk, pending.get("anchor") if pending.get("status.json") == run.sha256(
        ctx["status"]) else state.get("anchor"))
    if problem and ctx.get("sync_stop"):
        return  # the stop is being written: nothing of that status is merged into it
    if problem:  # the anchor is checked at every write, as resume checks it: a record made to fit an edit stops here
        raise changed(ctx, f"status.json does not match the driver's record: {problem}")
    merged = merge(ctx["sync_base"], status, disk, ctx["sync_own"])
    ctx["sync_base"] = copy.deepcopy(disk)  # what is merged now is on disk: a failed write never adds it twice
    for key in ("items", "totals", RUNS):  # in place: drive_item and run_session hold these very dicts
        if isinstance(status.get(key), dict) and isinstance(merged.get(key), dict):
            status[key].clear()
            status[key].update(merged.pop(key))
    for key in [key for key in status if key not in merged and key not in ("items", "totals", RUNS)]:
        status.pop(key)
    status.update(merged)


def changed(ctx, reason):
    """Return the stop for a record or status changed outside the steps; the write that records it is let through."""
    ctx["sync_stop"] = True
    return run.StateChanged(reason, "a person to read what changed, then project_run.py accept and project_step.py "
                                    "resume")


def merge(base, mine, disk, own):
    """Return the status on disk with what this process changed since base: its own items whole, counters added."""
    out = dict(disk)
    for key, value in mine.items():
        if key == "items":
            out[key] = merge_items(base.get(key) or {}, value, disk.get(key) or {}, own)
        elif key == "totals":
            out[key] = merge_totals(base.get(key) or {}, value, disk.get(key) or {})
        elif key == RUNS:  # each run records its item's live session too, so no second run starts beside it
            # layout 2: a run keeps the session it made itself; the slot below is one for the whole split, and a process
            # with none of its own takes the other's there (design 4.2, measured)
            out[key] = {**{name: one for name, one in (disk.get(key) or {}).items() if name not in own},
                        **{name: {**one, "session": one.get("session") if "ended" in mine else mine.get("session")}
                           for name, one in value.items() if name in own}}
        elif key == "ended":  # layout 2: every process's endings, kept; the streak is derived from them below
            out[key] = merge_ended(disk.get(key) or [], value)
        elif key == "session":  # one slot: a session this process ended clears only its own record
            if value is not None or disk.get(key) == base.get(key):
                out[key] = value
        elif value != base.get(key):
            out[key] = value
    if "ended" in mine:  # layout 2: the one slot names a session some run holds, else none (never a dead one)
        live = [one["session"] for one in (out.get(RUNS) or {}).values()
                if isinstance(one, dict) and isinstance(one.get("session"), dict)]
        out["session"] = mine.get("session") if mine.get("session") in live else (live[0] if live else None)
    if isinstance(out.get("ended"), list) and project_trust.ended_ok(out["ended"]):
        out["streak"] = project_trust.derived_streak(out["ended"])  # never the last writer's counter
    if "closed" in base and "closed" not in mine and disk.get("closed") == base["closed"]:
        out.pop("closed", None)  # a reopen: the close it reversed is still on disk, and nothing closed it again
    return out


def merge_ended(disk, mine):
    """Return the endings on disk and this process's, each once, oldest first: their union, not one side's."""
    seen, out = set(), []
    for one in [*disk, *mine]:
        key = (one.get("feature"), one.get("ended_at"), one.get("state")) if isinstance(one, dict) else None
        if key not in seen:
            seen.add(key)
            out.append(one)
    return sorted(out, key=lambda one: (str(one.get("ended_at")), str(one.get("feature")), str(one.get("state")))
                  ) if all(isinstance(one, dict) for one in out) else out


def merge_items(base, mine, disk, own):
    """Return the items: this process's own and those it changed; refuse one that two processes changed apart."""
    out = dict(disk)
    for name, entry in mine.items():
        if name in own or entry != base.get(name):
            if name not in own and disk.get(name) != base.get(name) and disk.get(name) != entry:
                raise run.Refused(f"two project steps changed {name} at once; a person reads status.json, then the "
                                  "lead runs project_step.py resume")
            out[name] = entry  # the same object: the running item's entry stays the one drive_item holds
    return out


def merge_totals(base, mine, disk):
    """Return the totals on disk plus what this process added to each counter."""
    out = dict(disk)
    for key, value in mine.items():
        old = base.get(key)
        if value == old:
            continue
        if isinstance(value, dict):
            had = disk.get(key) or {}
            out[key] = {**had, **{name: had.get(name, 0) + count - (old or {}).get(name, 0)
                                  for name, count in value.items()}}
        elif type(value) in (int, float) and type(old) in (int, float, type(None)):
            out[key] = (disk.get(key) or 0) + value - (old or 0)
        else:
            out[key] = value
    return out


def claim(status, item):
    """Record this process as the item's run, so a second run of the item is refused while it lives.

    A closed or shipped layout-2 split takes no run: its record and pull request describe the head it was closed at.
    """
    run.refuse_closed(status, f"a run of {item}")
    status.setdefault(RUNS, {})[item] = {"pid": os.getpid(), "start": run.start_time(os.getpid()), "at": run.now()}
