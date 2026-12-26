"""The checks before a step claims an item, the split a layout-2 command works on, and a person's step."""
import copy
import os

import check_backlog
import loop_paths
import person_step
import project_run as run
import project_run_folder
import project_run_outside
import project_sync as sync
from project_step_stale import clear_stale
from project_run import NotNow

DEFAULT_PARALLEL = 3  # features of a split that run at once; `run --max-parallel` sets another number


def check_parallel(ctx, status, item):
    """Refuse a feature's run while as many other features run as the cap allows (layout 2): the run waits, it is
    not failed. Each live run may spend its session cap, so the project budget check after this one still holds."""
    cap = ctx.get("max_parallel", DEFAULT_PARALLEL)
    if cap < 1:
        raise run.Refused(f"--max-parallel must be 1 or more, not {cap}")
    live = [name for name in run.live_runs(status, ctx) if name != item]
    if len(live) >= cap:
        raise NotNow(f"{cap} features are running ({', '.join(live)}), the most that run at once; start {item} once "
                     "one has ended, or run with a larger --max-parallel")


def ready(status):
    """Return the items a run may start now: ready or running, the repair item alone while there is one."""
    repair = (status.get("repair") or {}).get("item")
    names = [repair] if repair else list(status["items"])
    return [name for name in names if status["items"][name]["state"] in ("ready", "running")]


def catch_up(status, item):
    """Say whether a feature is parked because the driver found the project branch ahead of it (its own field `moved`,
    never the reason text a session wrote): run --feature then starts a catch-up session (design 4.5), which merges the
    branch into the feature's and delivers it again."""
    entry = status["items"].get(item) or {}
    return entry.get("state") == "parked" and entry.get("moved") is True


def split_to_drive(args):
    """Return the split a layout-2 command works on; tip, resume and finish take the only started one when none is
    named, and refuse and list them otherwise. None in layout 1 (and for a run, whose feature names its split)."""
    try:
        paths = loop_paths.records_setup.for_several(loop_paths.resolve(args.repo, args.specs))
    except loop_paths.NotSet as error:
        raise run.Refused(str(error))
    if paths.get("layout") != 2:
        return None
    feature = getattr(args, "feature", None)
    if feature:
        try:
            folder = loop_paths.feature_dir(paths, feature)
        except loop_paths.NotSet as error:
            raise run.Refused(str(error))
        if folder:
            return os.path.basename(os.path.dirname(folder))
    started, holding = [], []
    for name, folder in sorted(loop_paths.split_dirs(paths).items()):
        status = run.read_json(os.path.join(folder, "status.json"))
        if isinstance(status, dict) and not status.get("shipped"):
            started.append(name)
            holding += [name] if feature in (status.get("items") or {}) else []
    if feature:  # a repair item has no feature.md: the one split whose status holds it is its split
        if len(holding) == 1:
            return holding[0]
        raise run.Refused(f"there is no feature {feature!r} in {paths['folder']}")
    if len(started) != 1:
        raise run.Refused("name the split with --split: " + (
            f"{len(started)} splits are started ({', '.join(started)})" if started else "no split is started"))
    return started[0]


def person_change(script, word, args, change, note):
    """Run a person's step on a split (reopen, ship): refused in an agent's shell without the person's Allow of this
    exact command line, then under the lock: load, change, save and publish."""
    signal_name = check_backlog.agent_signal()
    if signal_name:
        why = person_step.use_grant(script, getattr(args, "words", None) or [word])
        if why:
            raise run.Refused(person_step.refusal(word, signal_name, why))
    ctx = run.context(args)
    if not run.layout2(ctx):
        raise run.Refused(f"{word} is for a split of a layout-2 specs folder; this project is not laid out in splits")
    run.take_lock(ctx)
    try:
        status = run.load_status(ctx)
        run.refuse_live(ctx, status, word)
        change(ctx, status)
        run.save(ctx, status)
        run.publish(ctx, f"{note}")
    finally:
        run.drop_lock(ctx)
    print(f"{word}: the split {ctx['split']} is now {run.split_state(status)}")
    return 0


def foreign(ctx, status, start):
    """Return the first commit (git) or chain entry (folder mode) after start that no driver delivered, else None."""
    tip = run.project_tip(ctx, status)
    if ctx.get("folder_mode"):
        return project_run_outside.foreign_since(project_run_folder.state_of(ctx), status, start, tip)
    return run.foreign_since(ctx["production"], status, start, tip)


def claimed(ctx, status, backlog, item):
    """Make the checks the driver's loop makes before an item, then mark it running as this process's run."""
    if run.layout2(ctx) and not loop_paths.FEATURE_NAME.match(item):  # before any paid session, not after it
        raise NotNow(f"{item!r} is not a feature name (3 to 48 characters: lowercase letters, digits and single "
                     "hyphens): it is renamed in the approved split, not run")
    run.stop_requested(ctx, status)
    if item in run.live_runs(status, ctx):
        raise NotNow(f"{item} is already running in another project_step.py run")
    if run.layout2(ctx):
        check_parallel(ctx, status, item)
    run.check_project(ctx, status["approval"])
    run.reconcile_delivery(ctx, status)
    run.retry_locks(ctx, status)
    run.budget_stop(ctx, status)
    run.streak_stop(ctx, status)
    run.settle(status, backlog)
    catching = run.layout2(ctx) and catch_up(status, item)
    start = (status["items"].get(item) or {}).get("base")
    if catching and start and foreign(ctx, status, start):
        raise NotNow(f"{item} is parked: the project branch holds a commit no driver delivered since it started; "
                     "a person reads it, removes the range from \"outside\" in status.json and runs accept")
    if item not in ready(status) and not catching:
        state = (status["items"].get(item) or {}).get("state", "not an item of this project")
        raise NotNow(f"{item} cannot run now ({state}); items that can: {', '.join(ready(status)) or 'none'}")
    if item != (status.get("repair") or {}).get("item"):
        green = status.get("tip_green") or [None, None]
        if green != [run.project_tip(ctx, status), run.suite_of(ctx, status)]:
            raise NotNow("the project branch tip has not been checked green since it moved: project_step.py tip")
    if run.layout2(ctx):
        clear_stale(ctx, status, item)  # an earlier attempt's result.json: cleared when committed, else named
    ctx["before"] = {key: copy.deepcopy(value) for key, value in status["items"][item].items()
                     if key in ("state", "reason", "moved", "catch_up")}
    sync.claim(status, item)
    if catching:
        status["items"][item].pop("moved", None)
        status["items"][item]["catch_up"] = True  # drive_item starts a session though a result.json is there
    run.open_item(ctx, status, item)
    return 0
