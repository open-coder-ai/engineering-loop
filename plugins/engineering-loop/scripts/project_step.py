"""Run the driver's own steps one at a time, so the lead session orchestrates and Python keeps every check."""
import os
import sys

if __name__ == "__main__":  # run only the plugin's source, as project_run.py does: the same flags, the same re-exec
    _NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it cannot exist
    os.environ.update(PYTHONPYCACHEPREFIX=_NOWHERE, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")  # children
    if not (sys.flags.no_site and sys.flags.no_user_site and sys.flags.ignore_environment
            and sys.pycache_prefix == _NOWHERE):
        _ARGV = [sys.executable, "-S", "-B", "-X", f"pycache_prefix={_NOWHERE}", "-E", "-s", os.path.abspath(__file__),
                 *sys.argv[1:]]
        if os.name == "nt":  # no exec there: run the flagged step and pass on its exit code
            import subprocess as _subprocess
            sys.exit(_subprocess.call(_ARGV))
        os.execv(sys.executable, _ARGV)
    sys.dont_write_bytecode = True

import argparse
import contextlib
import copy
import signal
import traceback

import dry_run_agent
import project_run as run
import project_sync as sync
import project_trust
from loop_md import console_replace


NotNow = run.NotNow  # a step the project is not ready for: refused, and the project is not marked stopped
EXITS = "exit codes: 0 done; 1 stopped (the stop is named); 2 refused, or an internal error; 130 interrupted"
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]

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
            run.publish(ctx, f"project status: stopped, {reason}")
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
        raise NotNow(f"the project is stopped ({status['stopped']['reason']}); needed: "
                     f"{status['stopped']['needs']}; then project_step.py resume")
    return status


def start(ctx, backlog, args):
    """Start the project as the driver's start does (pin, approval, preflight, project branch); run no item."""
    with run.synced(ctx):
        status = run.open_project(ctx, backlog)
    print(f"started: project branch {status['branch']}; next: project_step.py tip")
    return 0


def resume(ctx, backlog, args):
    """Carry on after a stop or a crash, as the driver's resume does before its loop: clear the stop, check again."""
    with run.synced(ctx):
        status = run.reopen_project(ctx, backlog)  # refuses on a person's stop, and while a session or run lives
        status["stopped"] = None
        return guarded(ctx, status, lambda: resumed(ctx, status))


def resumed(ctx, status):
    """Run resume's checks and the preflight, its probe session counted; save and say what is next."""
    run.check_project(ctx, status["approval"])
    run.reconcile_delivery(ctx, status)
    run.retry_locks(ctx, status)
    run.budget_stop(ctx, status)  # before the preflight: its probe is a paid session
    run.run_preflight(ctx, status=status)
    run.save(ctx, status)
    print(f"resumed: {run.item_states(status)}; next: project_step.py tip")
    return 0


def finish(ctx, backlog, args):
    """Write the final record as project_run.py finish does, once no item runs; it starts no session."""
    with run.synced(ctx):
        return run.close_project(ctx)  # refuses while any run or session of the project lives


def tip(ctx, backlog, args):
    """Run the suite on the project branch tip; red registers one repair item, red after a repair stops."""
    with run.synced(ctx):
        status = load(ctx, backlog)
        return guarded(ctx, status, lambda: tipped(ctx, status, backlog))


def tipped(ctx, status, backlog):
    """Check the tip (run.check_tip), record a green one for run and settle which items are ready (the first tip
    after start names them), or ready the repair item it registered."""
    repair = (status.get("repair") or {}).get("item")
    if repair and status["items"][repair]["state"] not in run.FINAL:
        raise NotNow(f"the repair item {repair} has not run yet: project_step.py run --item {repair}")
    run.check_project(ctx, status["approval"])
    name = run.check_tip(ctx, status)
    if name:
        status["items"][name]["state"] = "ready"
        run.save(ctx, status)
        print(f"tip: red; repair item {name} registered; next: project_step.py run --item {name}")
        return 1
    status["tip_green"] = [ctx["tip_checked"], run.suite_of(ctx, status)]  # the commit the suite ran on
    run.settle(status, backlog)  # as run does before an item: waiting, ready and blocked as the backlog has them
    run.save(ctx, status)
    print(f"tip: green at {status['tip_green'][0][:12]}; items ready: {', '.join(ready(status)) or 'none'}")
    return 0


def ready(status):
    """Return the items a run may start now: ready or running, the repair item alone while there is one."""
    repair = (status.get("repair") or {}).get("item")
    names = [repair] if repair else list(status["items"])
    return [name for name in names if status["items"][name]["state"] in ("ready", "running")]


def run_item(ctx, backlog, args):
    """Run one item as the driver does: its checks, its own session, its delivery. One item per call."""
    item = args.item
    sync.install(ctx, own=[item])
    with run.synced(ctx):
        status = load(ctx, backlog)
        code = guarded(ctx, status, lambda: claimed(ctx, status, backlog, item))
        ctx["sync_base"] = copy.deepcopy(status)
    if code:
        return code
    try:
        return guarded(ctx, status, lambda: drive(ctx, status, item))
    finally:
        listen()  # the session's kill is over: a signal ends the wait for the lock below
        with run.synced(ctx, status):
            (status.get(sync.RUNS) or {}).pop(item, None)
            run.save(ctx, status)


def claimed(ctx, status, backlog, item):
    """Make the checks the driver's loop makes before an item, then mark it running as this process's run."""
    run.stop_requested(ctx, status)
    if item in run.live_runs(status, ctx):
        raise NotNow(f"{item} is already running in another project_step.py run")
    run.check_project(ctx, status["approval"])
    run.reconcile_delivery(ctx, status)
    run.retry_locks(ctx, status)
    run.budget_stop(ctx, status)
    if status["streak"] >= ctx["cfg"]["stop_after"]:
        raise run.Stopped(f"{status['streak']} items in a row are failed or parked", "a person to read the reasons")
    run.settle(status, backlog)
    if item not in ready(status):
        state = (status["items"].get(item) or {}).get("state", "not an item of this project")
        raise NotNow(f"{item} cannot run now ({state}); items that can: {', '.join(ready(status)) or 'none'}")
    if item != (status.get("repair") or {}).get("item"):
        green = status.get("tip_green") or [None, None]
        if green != [run.project_tip(ctx, status), run.suite_of(ctx, status)]:
            raise NotNow("the project branch tip has not been checked green since it moved: project_step.py tip")
    sync.claim(status, item)
    run.open_item(ctx, status, item)
    return 0


def drive(ctx, status, item):
    """Drive the item through the driver's own path (drive_item); a green delivery leaves its tip checked."""
    run.drive_item(ctx, status, item, run.item_prompt(status, item))
    entry = status["items"][item]
    if entry["state"] == "merged" and ctx.get("suite_green"):
        with run.synced(ctx, status):
            status["tip_green"] = [ctx["suite_green"][0], list(ctx["suite_green"][1])]
            run.save(ctx, status)
    run.stop_at_park(ctx, status, item)
    return 0 if entry["state"] == "merged" else 1


def listen(handler=None):
    """Make a termination signal end the step as Ctrl-C does (interrupted), or set another handler for them all."""
    for number in SIGNALS:
        signal.signal(number, handler or interrupted)


def interrupted(number, frame):
    """Turn a signal into KeyboardInterrupt (run_session then ends the session's group); until ctx["killed"] listens
    again, further signals are ignored, so a second one never aborts that kill."""
    listen(signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv=None):
    """Run a step; exit 0 done, 1 a stop (named), 2 refused or an internal error (said), 130 interrupted."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, epilog=EXITS, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in (
        ("start", start, "start the project as project_run.py start does, and run no item"),
        ("resume", resume, "after a stop or a crash: clear the stop (a person's stop is lifted by the person first) "
                           "and make resume's checks and preflight again"),
        ("tip", tip, "run the suite on the project branch tip; a red tip registers one repair item"),
        ("run", run_item, "run one item: its checks, its own agent session, its delivery into the project branch"),
        ("finish", finish, "write the final record and print the pull request command; it starts no session"),
    ):
        sub = commands.add_parser(name, help=text, epilog=EXITS, allow_abbrev=False)
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--specs", help="use this specs repo instead of the saved one")
        if name == "run":
            sub.add_argument("--item", required=True, help="the item, as status.json names it (W001, R001)")
        sub.set_defaults(step=function, agent="claude", agent_command=None, gh="gh", backlog_check=None,
                         preflight=None, gate_check=None)  # the checks are the real ones: no override here
    args = parser.parse_args(argv)
    listen()  # ended from outside: the item session's group ends too, as on Ctrl-C
    adopted = project_trust.adopt_orphans()
    try:
        ctx, backlog = run.prepare(args)
        ctx["preflight"] = dry_run_agent.step_preflight(ctx["folder"], ctx["production"]) or ctx["preflight"]
        sync.install(ctx)
        ctx["killed"] = listen
        return args.step(ctx, backlog, args)
    except run.Stopped as halt:
        print(f"stopped: {halt.reason}; needed: {halt.needs}")
        return 1
    except run.Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted: the step and its item session were ended", file=sys.stderr)
        return 130
    except Exception as error:  # neither a stop nor a refusal: said apart; guarded() recorded it where it could
        traceback.print_exc()
        print(f"error: internal error ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    finally:
        if adopted:
            project_trust.release_orphans()


if __name__ == "__main__":
    sys.exit(main())
