"""project_step.py retry: put a failed item or feature back to ready, under the lock, with the run's own checks."""
import project_run as run
import project_status_rebuild
import project_sync as sync
from project_run import NotNow
from project_step_stale import left_checkout
from project_step_steps import load

RETRIES = 2  # the most times one item may be retried: a third failure is for a person to read
CLEARED = ("moved", "catch_up", "own_spec", "session_ids", "delivering", "guard_scan")


def retry(ctx, backlog, args):
    """Reset a failed or parked item (layout 1) or feature (layout 2) so `run` can start it again; refuse when live."""
    item = args.feature or args.item
    if run.layout2(ctx) != bool(args.feature):
        raise run.Refused("name the feature with --feature in a split, the item with --item in a layout-1 project")
    sync.install(ctx, own=[item])
    with run.synced(ctx):
        status = load(ctx, backlog)
        entry = status["items"].get(item)
        if entry is None:
            raise run.Refused(f"{item} is not an item of this project")
        if item in run.live_runs(status, ctx):
            raise NotNow(f"{item} has a live run or session (its claim): retry it once that run has ended; "
                         "project_run.py clear-session closes a launch that was killed")
        if entry["state"] not in ("failed", "parked"):
            raise NotNow(f"{item} is {entry['state']}, not failed or parked: only those are retried")
        if entry.get("moved"):
            raise NotNow(f"{item} is parked because the project branch moved: project_step.py run catches it up")
        if entry.get("retries", 0) >= RETRIES:
            raise NotNow(f"{item} has been retried {RETRIES} times already: a person reads why it fails")
        failure = entry.get("reason")
        entry.update(state="waiting", reason=None, attempts=0, elapsed=0.0, retries=entry.get("retries", 0) + 1,
                     last_failure=failure)
        for name in CLEARED:
            entry.pop(name, None)
        (status.get("runs") or {}).pop(item, None)  # a claim whose process is gone
        run.settle(status, backlog)
        project_status_rebuild.rebuild(ctx, status)
        run.save(ctx, status)
        run.publish(ctx, f"{item} retried by the lead")
    left = left_checkout(ctx, item) if run.layout2(ctx) else None
    print(f"retried: {item} is {entry['state']} again (retry {entry['retries']} of {RETRIES}; it ended: {failure})"
          + (f"; the checkout of the earlier attempt at {left} is cleared or kept aside at its next run" if left
             else "") + f"; next: project_step.py run {run.item_words(ctx, item)}")
    return 0
