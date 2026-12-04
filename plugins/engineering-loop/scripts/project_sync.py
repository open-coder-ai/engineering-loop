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
    ctx.update(sync=guard, sync_depth=0, sync_own=set(own), sync_base=None)


def hold(ctx):
    """Take the project lock, waiting while another live process holds it; refuse after LIMIT seconds."""
    end = time.monotonic() + LIMIT
    while True:
        try:
            return run.take_lock(ctx)
        except run.Refused:
            if not run.holder_alive(run.read_json(ctx["lock"]) or {}) or time.monotonic() >= end:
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
    """Judge the next write against the record on disk (another step may have written), and merge its status."""
    ctx["written"] = None  # changed_state and record_state read the record on disk, not this process's copy
    ctx.pop("anchor", None)
    ctx.pop(run.ITEM_LOCKS, None)
    disk = run.read_json(ctx["status"])
    if status is None or ctx["sync_base"] is None or not isinstance(disk, dict):
        return  # nothing to merge; a status changed outside the steps is found by save's own check
    merged = merge(ctx["sync_base"], status, disk, ctx["sync_own"])
    for key in ("items", "totals", RUNS):  # in place: drive_item and run_session hold these very dicts
        if isinstance(status.get(key), dict) and isinstance(merged.get(key), dict):
            status[key].clear()
            status[key].update(merged.pop(key))
    for key in [key for key in status if key not in merged and key not in ("items", "totals", RUNS)]:
        status.pop(key)
    status.update(merged)


def merge(base, mine, disk, own):
    """Return the status on disk with what this process changed since base: its own items whole, counters added."""
    out = dict(disk)
    for key, value in mine.items():
        if key == "items":
            out[key] = merge_items(base.get(key) or {}, value, disk.get(key) or {}, own)
        elif key == "totals":
            out[key] = merge_totals(base.get(key) or {}, value, disk.get(key) or {})
        elif key == RUNS:
            out[key] = {**{name: one for name, one in (disk.get(key) or {}).items() if name not in own},
                        **{name: one for name, one in value.items() if name in own}}
        elif key == "session":  # one slot: a session this process ended clears only its own record
            if value is not None or disk.get(key) == base.get(key):
                out[key] = value
        elif value != base.get(key):
            out[key] = value
    return out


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


def live_runs(status):
    """Return the items whose project_step run process is still alive."""
    return [name for name, one in (status.get(RUNS) or {}).items()
            if project_trust.same_process(one.get("pid"), one.get("start"), run.alive)]


def claim(status, item):
    """Record this process as the item's run, so a second run of the item is refused while it lives."""
    status.setdefault(RUNS, {})[item] = {"pid": os.getpid(), "start": run.start_time(os.getpid()), "at": run.now()}
