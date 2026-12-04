"""Make the driver's checks around one item's sub-agent: start the project, begin an item, deliver it."""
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
import re
import time
import uuid

import loop_paths
import project_run as run
import project_trust
from loop_md import console_replace

MODE = "sub-agent"  # how the totals count a session the project session's sub-agent ran
STEP = "step"  # an item's begin record in status.json: deliver needs one, and begin refuses a second


class OutOfOrder(run.Refused):
    """A step called out of order: refused, and the project is not marked stopped."""


def slug_of(item, backlog):
    """Return the spec folder slug for an item: its backlog title, lowercased, else its id."""
    title = next((one["title"] for one in backlog if one["id"] == item), "") or ""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    return slug if loop_paths.SLUG.match(slug) else item.lower()


def reserve(ctx, status, item, backlog):
    """Reserve the item's spec folder and loop/ branch as `loop_paths.py reserve --item --base` does; return it."""
    slug, token = slug_of(item, backlog), uuid.uuid4().hex
    record = {"item": item, "base": status["branch"], "approval": loop_paths.approval_hash(ctx)}
    try:
        number, name = loop_paths.claim(ctx, slug, token, item=record)
        if run.run_git(ctx["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0:
            number, name = loop_paths.publish(ctx, number, name, slug, token, record)
    except loop_paths.Failed as error:
        raise run.Refused(f"cannot reserve {item}'s spec folder: {error}")
    return os.path.join(ctx["folder"], name)


def guarded(ctx, status, step):
    """Run a step as the driver's loop runs an item: a stop is recorded and published, a refusal recorded too."""
    status["stopped"] = None
    try:
        return step()
    except OutOfOrder:
        raise
    except run.Stopped as stop:
        status["stopped"] = {"reason": stop.reason, "needs": stop.needs}
        run.save(ctx, status, force=True)
        reason, needs = status["stopped"]["reason"], status["stopped"]["needs"]
        run.publish(ctx, f"project status: stopped, {reason}")
        print(f"stopped: {reason}; needed: {needs}")
        return 1
    except run.Refused as error:
        status["stopped"] = {"reason": str(error), "needs": "a person to fix what stopped the step"}
        run.save(ctx, status, force=True)
        raise


def start(ctx, backlog, args):
    """Start the project as the driver's start does (pin, approval, preflight, project branch); run no item."""
    status = run.open_project(ctx, backlog)
    print(f"started: project branch {status['branch']}; next: project_step.py begin --item [the next item]")
    return 0


def begin(ctx, backlog, args):
    """Make every check the driver makes before an item session; record the item begun and print its folders."""
    status = run.reopen_project(ctx, backlog)
    held = next((name for name, entry in status["items"].items() if entry.get(STEP)), None)
    if held:
        raise OutOfOrder(f"{held} is begun and not delivered: run project_step.py deliver --item {held} first")
    return guarded(ctx, status, lambda: open_step(ctx, status, backlog, args.item))


def open_step(ctx, status, backlog, item):
    """Check, in the driver's order, that this item is the next one; count its session and record it begun."""
    chosen, prompt = run.next_item(ctx, status, backlog)
    if chosen is None:
        raise OutOfOrder("no item is left to begin: run project_run.py finish for the final record")
    if chosen != item:
        raise OutOfOrder(f"{item} is not the next item: the driver's order begins {chosen} now")
    entry, spec = run.open_item(ctx, status, item)
    session = not run.result_of(spec, item)
    if session:
        why, spec = run.attempt_check(ctx, entry, spec)
        if why:
            entry.update(state="failed", reason=why)
            run.end_item(ctx, status, item, entry, spec)
            return 1
        run.check_project(ctx, status["approval"])  # the agent does not check at step 0
        run.budget_stop(ctx, status)  # what run_session checks before any launch
        run.check_plugin(status, ctx)
        spec = spec or reserve(ctx, status, item, backlog)
        entry["attempts"] += 1
        totals = status["totals"]
        totals["sessions"] += 1
        totals.setdefault("modes", {})[MODE] = totals.get("modes", {}).get(MODE, 0) + 1
        entry.setdefault("session_modes", []).append(MODE)
        ctx["last_session"] = {"item": item, "session_id": "not yet given (a sub-agent)", "number": totals["sessions"]}
    entry[STEP] = {"at": run.now(), "clock": time.time(), "attempt": entry["attempts"], "session": session}
    run.save(ctx, status)
    name = os.path.basename(spec)
    print(f"begun: {item} attempt {entry['attempts']}" + ("" if session else " (its result is in: deliver it)"))
    print(f"spec folder: {spec}\nbranch: loop/{name}\nbase: {status['branch']} at {entry['base']}")
    print(f"work in: {ctx['production']}\nprompt: {prompt}")
    print(f"then: project_step.py deliver --item {item} [--session the sub-agent's session id]")
    return 0


def deliver(ctx, backlog, args):
    """Make every check the driver makes after an item session, and deliver a merged result as the driver does."""
    status = run.reopen_project(ctx, backlog)
    entry = status["items"].get(args.item)
    if not isinstance(entry, dict) or not entry.get(STEP):
        raise OutOfOrder(f"{args.item} has no begin record: run project_step.py begin --item {args.item} first")
    return guarded(ctx, status, lambda: close_step(ctx, status, args.item, entry, args.session))


def count_step(ctx, status, item, entry, session_id):
    """Add the item's time and, once, its session's usage: from its transcripts when given an id, else unmeasured."""
    step = entry[STEP]
    if step.get("counted"):
        return
    if step.get("session"):
        entry["elapsed"] = (entry.get("elapsed") or 0.0) + max(0.0, time.time() - step["clock"])
        recovered = run.recover_usage(session_id, step["clock"] - 5) if session_id else None
        run.add_usage(status["totals"], "", recovered)  # no output: unmeasured unless the transcripts say
        if session_id:
            entry.setdefault("session_ids", []).append(session_id)
            ctx["last_session"] = {"item": item, "session_id": session_id, "number": status["totals"]["sessions"]}
    step["counted"] = True
    run.save(ctx, status)  # a rerun after a crash from here on counts nothing twice


def close_step(ctx, status, item, entry, session_id):
    """Judge the item's result and deliver it through the driver's own path; return the exit code."""
    run.check_project(ctx, status["approval"])  # what the driver's loop checks first, every time round
    count_step(ctx, status, item, entry, session_id)
    run.reconcile_delivery(ctx, status)  # a delivery cut off by a crash is settled first
    run.retry_locks(ctx, status)
    if entry["state"] in run.FINAL:
        entry.pop(STEP)
        run.save(ctx, status)
        print(f"{item}: {entry['state']}")
        return 0 if entry["state"] == "merged" else 1
    spec = run.spec_for(ctx, item, entry["floor"])
    run.record_item_lock(ctx, spec)  # the first hash of each locked test, kept outside the specs repo
    step, hours = entry.pop(STEP), ctx["cfg"]["hours"]
    if not run.result_of(spec, item):
        why, _ = run.attempt_check(ctx, entry, None)
        if not why:
            run.save(ctx, status)
            print(f"{item}: no result.json; begin it again (attempt {entry['attempts'] + 1} of 2)")
            return 1
        entry.update(state="failed", reason=why)
    elif step.get("session") and entry["elapsed"] > hours * 3600:  # the driver ends a session there; nothing ends this
        entry.update(state="failed", reason=f"the item's time limit of {hours:g} hours is used up: its result came "
                                            "after it")
    else:
        run.judge_result(ctx, status, item, entry, spec)
    run.end_item(ctx, status, item, entry, spec)
    run.stop_at_park(ctx, status, item)
    return 0 if entry["state"] == "merged" else 1


def main(argv=None):
    """Run a step; exit 0 when it is done, 1 when a stop condition holds (named), 2 when it is refused."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in (
        ("start", start, "start the project as project_run.py start does, and run no item"),
        ("begin", begin, "check that the item is the next one and record it begun; print what its sub-agent needs"),
        ("deliver", deliver, "check the item's result and deliver it into the project branch, as the driver does"),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--specs", help="use this specs repo instead of the saved one")
        sub.add_argument("--backlog-check", help="command line of the approval check; test and sandbox only")
        sub.add_argument("--preflight", help="command line of the preflight check; test and sandbox only")
        sub.add_argument("--gate-check", help="command line of the merge check; test and sandbox only")
        if name != "start":
            sub.add_argument("--item", required=True, help="the item, as status.json names it (W001, R001)")
        if name == "deliver":
            sub.add_argument("--session", help="the sub-agent's session id: its usage is read from its transcripts")
        sub.set_defaults(run=function, agent="claude", agent_command=None, gh="gh")
    args = parser.parse_args(argv)
    adopted = project_trust.adopt_orphans()
    try:
        ctx, backlog = run.prepare(args)
        run.take_lock(ctx)
        try:
            return args.run(ctx, backlog, args)
        finally:
            run.drop_lock(ctx)
    except run.Stopped as halt:
        print(f"stopped: {halt.reason}; needed: {halt.needs}")
        return 1
    except run.Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if adopted:
            project_trust.release_orphans()


if __name__ == "__main__":
    sys.exit(main())
