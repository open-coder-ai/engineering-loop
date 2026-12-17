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
import copy
import json
import signal
import traceback

import check_backlog
import dry_run_agent
import folder_context
import model_choice
import person_step
import project_run as run
import project_run_stop
import project_sync as sync
import project_trust
import tip_box
from loop_md import console_replace
from project_step_claim import DEFAULT_PARALLEL, catch_up, claimed, person_change, ready, split_to_drive  # noqa: F401
from project_step_clone import (  # noqa: F401
    LOCATION_NAMES, clone_environment, make_work, origin_url, plain_clone, prepare_feature, write_item,
)
from project_step_retry import retry
from project_step_steps import guarded, load, resumed, tipped  # noqa: F401
from project_step_work import (  # noqa: F401
    GIT_FILES, GIT_PATHS, KEPT, LOCAL_REFS, SHAS, cache_file, clear_path, git_dir_unexpected, git_in, held_by_origin,
    hide_commit_graphs, holds_nothing_to_lose, kept_folders, reflog_shas, regenerable, remove_work,
    restore_commit_graphs, settle_left, work_folder,
)

NotNow = run.NotNow  # a step the project is not ready for: refused, and the project is not marked stopped
EXITS = ("exit codes: 0 done; 1 stopped (the stop is named), or a failed item or a red tip (no stop: its output "
         "names the next step); 2 refused, or an internal error; 130 interrupted")
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]


def start(ctx, backlog, args):
    """Start the project as the driver's start does (pin, approval, preflight, project branch); run no item."""
    if run.layout2(ctx) and folder_context.lacks_origin(run, ctx):
        raise run.Refused("a split runs its features in checkouts of their own, made from the production repo's origin "
                          "(design OQ-8): this repo has no origin, so parallel runs cannot start; add one "
                          "(git remote add origin <address>), push the default branch, then start")
    with run.synced(ctx):
        status = run.open_project(ctx, backlog)
    print(f"started: project branch {status['branch']}; next: project_step.py tip")
    return 0


def held_by_a_person(ctx, status, args):
    """Refuse an agent's resume of a stop only a person lifts (the `Stop after` brake, an approval park that stands):
    only `resume --lift-stop`, run with the person's Allow at the app's prompt, lifts it. A person's own terminal is
    free."""
    signal = check_backlog.agent_signal()
    if not signal:
        return
    held = project_run_stop.person_hold(status)
    if not held and status["streak"]:  # the brake holds before any step records it
        run.check_project(ctx, status["approval"])
        if status["streak"] >= ctx["cfg"]["stop_after"]:
            held = f"{run.STREAK_WORDS} {status['streak']} failed or parked features"
    if not held:
        return
    if not args.lift_stop:
        raise run.Refused(f"{held}: only a person lifts it, so run `project_step.py resume --lift-stop` at the app's "
                          "permission prompt (the person's Allow), or report it and stop; never resume around it")
    why = person_step.use_grant("project_step.py", getattr(args, "words", None) or ["resume", "--lift-stop"])
    if why:
        raise run.Refused(person_step.refusal("resume", signal, why))


def resume(ctx, backlog, args):
    """Carry on after a stop or a crash, as the driver's resume does before its loop: clear the stop, check again."""
    ctx["lift_stop"] = args.lift_stop  # approval_hold lets a granted --lift-stop through; its grant is checked below
    with run.synced(ctx):
        status = run.reopen_project(ctx, backlog)  # refuses on a person's stop, and while a session or run lives
        held_by_a_person(ctx, status, args)
        status["stopped"] = None
        return guarded(ctx, status, lambda: resumed(ctx, status))


def finish(ctx, backlog, args):
    """Write the final record as project_run.py finish does, once no item runs; it starts no session."""
    with run.synced(ctx):
        return run.close_project(ctx)  # refuses while any run or session of the project lives


def tip(ctx, backlog, args):
    """Run the suite on the project branch tip; red registers one repair item, red after a repair stops."""
    with run.synced(ctx):
        status = load(ctx, backlog)
        return guarded(ctx, status, lambda: tipped(ctx, status, backlog))


def reopen(args):
    """Reverse a finish, as a person: the split takes runs again, and the next finish writes a new record."""
    return person_change("project_step.py", "reopen", args, run.reopen_split, "split reopened by a person")


def ship(args, script="loop_features.py"):
    """Record, as a person, that the split's final pull request merged: the split takes no feature or run again."""
    return person_change(script, "ship", args, lambda ctx, status: run.ship_split(status),
                         "split shipped, its pull request merged")


def run_item(ctx, backlog, args):
    """Run one item (layout 1) or feature (layout 2) as the driver does: its checks, its own session, its delivery."""
    item = args.feature or args.item
    if run.layout2(ctx) != bool(args.feature):
        raise run.Refused("name the feature with --feature in a split, the item with --item in a layout-1 project")
    sync.install(ctx, own=[item])
    ctx["max_parallel"] = args.max_parallel
    with run.synced(ctx):
        status = load(ctx, backlog)
        code = guarded(ctx, status, lambda: claimed(ctx, status, backlog, item))
        ctx["sync_base"] = copy.deepcopy(status)
    if code:
        return code
    try:
        if run.layout2(ctx):
            try:
                guarded(ctx, status, lambda: prepare_feature(ctx, status, item))  # outside the lock: it clones
            except run.Refused:
                with run.synced(ctx, status):  # nothing ran: the feature's entry is as it was before this call
                    entry = status["items"][item]
                    entry.pop("catch_up", None)
                    entry.update(ctx.get("before") or {})
                    run.save(ctx, status)
                raise
        return guarded(ctx, status, lambda: drive(ctx, status, item))
    finally:
        listen()  # the session's kill is over: a signal ends the wait for the lock below
        with run.synced(ctx, status):
            (status.get(sync.RUNS) or {}).pop(item, None)
            run.save(ctx, status)
        if ctx.get("work") and status["items"][item]["state"] == "merged":
            remove_work(ctx["work"])  # delivered: nothing of the checkout is needed again


def drive(ctx, status, item):
    """Drive the item through the driver's own path (drive_item); a green delivery leaves its tip checked."""
    run.drive_item(ctx, status, item, run.item_prompt(status, item))
    entry = status["items"][item]
    entry.pop("catch_up", None)
    if entry["state"] == "merged" and ctx.get("suite_green"):
        with run.synced(ctx, status):
            tip_box.green(ctx, status, ctx["suite_green"][0], list(ctx["suite_green"][1]))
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
        ("retry", retry, "put a failed item (--item) or feature (--feature) back to ready, as its own run: same "
                         "lock and claim checks, at most 2 retries each; the project's stop rules still count"),
        ("finish", finish, "write the final record; the finish report names the pull request command; no session"),
        ("reopen", reopen, "a person's step: reverse a finish of a layout-2 split so it takes runs again"),
    ):
        sub = commands.add_parser(name, help=text, epilog=EXITS, allow_abbrev=False)
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--specs", help="use this specs repo instead of the saved one")
        model_choice.add_flags(sub)  # start names them; resume, tip and run use the recorded answer unless given again
        if name == "resume":
            sub.add_argument("--lift-stop", action="store_true", help="a person's step: lift a stop only a person "
                             "lifts (the Stop after brake, an approval park); an agent runs it only with the person's "
                             "grant")
        sub.add_argument("--split", help="layout 2: the split to drive (start and reopen name it; a run finds it from "
                                         "the feature; tip, resume and finish take the only started one)")
        if name == "run":
            sub.add_argument("--max-parallel", type=int, default=DEFAULT_PARALLEL, help=(
                f"layout 2: the most features that run at once (default {DEFAULT_PARALLEL}); a run past it waits"))
        if name in ("run", "retry"):
            which = sub.add_mutually_exclusive_group(required=True)
            which.add_argument("--item", help="layout 1: the item, as status.json names it (W001, R001)")
            which.add_argument("--feature", help="layout 2: the feature, as status.json names it")
        sub.set_defaults(step=function, agent="claude", agent_command=None, gh="gh", backlog_check=None,
                         preflight=None, gate_check=None)  # the checks are the real ones: no override here
    args = parser.parse_args(argv)
    args.words = list(sys.argv[1:] if argv is None else argv)  # the command line a person's grant names
    args.feature = getattr(args, "feature", None)
    listen()  # ended from outside: the item session's group ends too, as on Ctrl-C
    adopted = project_trust.adopt_orphans()
    try:
        if args.step is reopen:
            return reopen(args)
        if not args.split:
            args.split = split_to_drive(args) if args.command != "start" else None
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
