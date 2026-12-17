"""The helpers behind the driver's steps: the guard that records a stop, the status load, resume's and tip's checks."""
import contextlib
import copy
import sys

import project_run as run
import tip_box
from project_run import NotNow
from project_step_claim import ready


def guarded(ctx, status, step):
    """Run a step as the driver's loop runs an item: a stop is recorded and published, a refusal recorded too."""
    try:
        return step()
    except NotNow:
        raise
    except run.Stopped as stop:
        with run.synced(ctx, status):  # the specs repo commit too: one git writer at a time
            status["stopped"] = run.stop_entry(stop)
            run.save(ctx, status, force=True)
            reason, needs = status["stopped"]["reason"], status["stopped"]["needs"]
            run.publish(ctx, f"stopped, {reason}")
        print(f"stopped: {reason}; needed: {needs}")
        return 1
    except Exception as error:  # a refusal, or an internal error: either is recorded as the stop, then raised
        internal = not isinstance(error, run.Refused)
        status["stopped"] = {"reason": f"internal error: {type(error).__name__}: {error}" if internal else str(error),
                             "needs": "a person to fix what stopped the step"}
        with contextlib.suppress(Exception) if internal else contextlib.nullcontext():
            run.save(ctx, status, force=True)
        raise


def load(ctx, backlog):
    """Load the status through resume's checks (hash record, anchor, plugin pin, backlog); refuse a stopped one."""
    status = run.reopen_project(ctx, backlog, one_session=False)
    ctx["sync_base"] = copy.deepcopy(status)
    if status.get("stopped"):
        if status["stopped"]["reason"].startswith(run.STREAK_WORDS):  # the person's brake: a stop, named, exit 1
            raise run.Stopped(status["stopped"]["reason"], status["stopped"]["needs"], person=True)
        raise NotNow(f"the project is stopped ({status['stopped']['reason']}); needed: "
                     f"{status['stopped']['needs']}; then project_step.py resume")
    if status["streak"]:  # the brake holds before any step records it: a stop, named, whoever asks
        run.check_project(ctx, status["approval"])  # reads preflight.md: the `Stop after` number
        run.streak_stop(ctx, status)  # raises Stopped (person=True) at the number; nothing is recorded by it here
    return status


def resumed(ctx, status):
    """Run resume's checks and the preflight, its probe session counted; save and say what is next."""
    run.check_project(ctx, status["approval"])
    run.reconcile_delivery(ctx, status)
    run.retry_locks(ctx, status)
    run.budget_stop(ctx, status)  # before the preflight: its probe is a paid session
    run.run_preflight(ctx, status=status)
    if status["streak"] >= ctx["cfg"]["stop_after"]:  # the person's resume lifts the Stop after stop, and says so
        print(f"resume: the Stop after stop is lifted: {', '.join(run.lift_streak(status))} no longer count")
    run.save(ctx, status)
    print("resumed: the checks and the preflight passed; next: project_step.py tip")
    return 0


def tipped(ctx, status, backlog):
    """Check the tip (run.check_tip): a green one is recorded with its box state, a red one readies a repair item."""
    repair = (status.get("repair") or {}).get("item")
    if repair and status["items"][repair]["state"] not in run.FINAL:
        raise NotNow(f"the repair item {repair} has not run yet: project_step.py run {run.item_words(ctx, repair)}")
    run.check_project(ctx, status["approval"])
    name = run.check_tip(ctx, status)
    cause = ctx.pop("suite_cause", None)
    if name and cause:  # as check 6 does: the failing command, its exit and the last lines it said, on the console
        print(f"tip: `{cause['command']}` {cause['what']}", file=sys.stderr)
        for line in cause["tail"]:
            print(f"tip:     | {line[:200]}", file=sys.stderr)
    if name:
        status["items"][name]["state"] = "ready"
        run.save(ctx, status)
        print(f"tip: red; repair item {name} registered; next: project_step.py run {run.item_words(ctx, name)}")
        return 1
    tip_box.green(ctx, status, ctx["tip_checked"], run.suite_of(ctx, status))  # the commit the suite ran on
    run.settle(status, backlog)  # as run does before an item: waiting, ready and blocked as the backlog has them
    run.save(ctx, status)
    live = set(run.live_runs(status, ctx))  # a feature with a live run or session is running, not ready
    waiting = [name for name in ready(status) if name not in live]
    caught = [name for name, entry in status["items"].items() if entry.get("state") == "parked" and entry.get("moved")]
    print(f"tip: green at {status['tip_green'][0][:12]}; items ready: {', '.join(waiting) or 'none'}"
          + (f"; running now: {', '.join(sorted(live))}" if live else "")
          + (f"; parked for a catch-up (run them again): {', '.join(caught)}" if caught else ""))
    return 0
