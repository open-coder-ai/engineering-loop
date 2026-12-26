"""Approved changes and drops of a tests lock, from check_tests_locked.py (H5 split, moved unchanged)."""
import os
import shlex
import records_looked
from loop_md import is_build_output, read_text, tracked_at
from check_tests_locked_parse import (InvalidLock, approver, lock_path, locked_files, names_a_person, parse_lock,
                                      spec_names, split_of)

def entries_of(locks):
    """Return every (task, file) any of the lock versions held."""
    return {(task, name) for data in locks for task, held in data["tasks"].items() for name in held["files"]}


def approved_changes(data):
    """Return the (file, new hash) pairs the lock's own change record says a person approved."""
    return {
        (change["file"], change["to"])
        for change in data["changes"]
        if "to" in change and change["reason"] and change["approved_by"] and approver(change["approved_by"])
    }


def hashes_held(history, data):
    """Return ({file: first hash held}, {file: every hash held}) over the old lock versions, oldest first, and now."""
    first, held = {}, {}
    for lock_was in [*reversed(history), data]:
        for name, value in locked_files(lock_was).items():
            first.setdefault(name, value)
            held.setdefault(name, set()).add(value)
    return first, held


def starts_elsewhere(change, first, known=()):
    """Say whether a change starts from a hash other than the first one committed, bar a project correction.

    A correction of an earlier item's test is first locked at its new hash; its `from` is then one the project held.
    """
    return change["from"] != first and not (change.get("to") == first and change["from"] in known)


def approved_drops(data, tracked=()):
    """Return the (task, file) entries the lock records as dropped with a reason and an approver, for build output."""
    return {
        (change["task"], change["file"])
        for change in data["changes"]
        if change.get("dropped") and change["reason"] and change["approved_by"]
        and approver(change["approved_by"])
        and is_build_output(change["file"], tracked=tracked)
    }


def dry_run_of(spec_dir):
    """Return the dry-run sandbox the spec folder is in, or None."""
    from dry_run_agent import MARKER
    folder = os.path.realpath(spec_dir)
    while not os.path.exists(os.path.join(folder, MARKER)):
        if os.path.dirname(folder) == folder:
            return None
        folder = os.path.dirname(folder)
    return folder


def ask_line(args, files):
    """Return (the line that asks for this approval, as it is run here, the dry run's sandbox or None)."""
    import interpreter
    from agent_seal_ask import AGENTS
    scripts, sandbox = os.path.dirname(os.path.abspath(__file__)), dry_run_of(args.spec_dir)
    folder = getattr(args, "folder", None)
    words = ["ask", shlex.quote(os.path.abspath(args.spec_dir)), "--task", shlex.quote(args.task),
             "--repo", shlex.quote(os.path.abspath(folder or args.repo))]
    words += ["--folder"] if folder else []
    words += ["--agent", args.approved_by] if args.approved_by in AGENTS[1:] else []
    words += [shlex.quote(name) for name in files]
    if not sandbox:
        return interpreter.script_command(os.path.join(scripts, "agent_seal_ask.py"), *words), None
    through = ["exec", "--dir", shlex.quote(sandbox), "agent_seal_ask.py", *words]
    return interpreter.script_command(os.path.join(scripts, "dry_run.py"), *through), sandbox


def unsealed_change(args, changes):
    """Refuse a changed test an agent is named for, when its APPROVE of exactly this change was never sealed."""
    if names_a_person(args.approved_by):
        return None
    import agent_seal
    missing = agent_seal.unapproved(args.spec_dir, args.approved_by, changes)
    if not missing:
        return None
    ask, dry = ask_line(args, missing)
    print(f"tests locked: REFUSED (no {args.approved_by} returned APPROVE for this change of: {', '.join(missing)}). "
          f"A name approves nothing.{agent_seal.not_approved(args.spec_dir)} Print the Agent call, start it in the "
          f"foreground, then lock again:\n{ask}\n"
          + ("This is a dry run: run the lock line through the same `dry_run.py exec` too.\n" if dry else "")
          + "Or a person reads the change and runs lock with --approved-by person:[name] in their own terminal.")
    return 1


def drop_entries(data, args):
    """Drop the named build-output entries from the task's files; return an exit code on refusal, else None."""
    if not (args.reason and args.approved_by):
        print("tests locked: REFUSED (--drop needs --reason and --approved-by)")
        return 1
    if not approver(args.approved_by):
        print(f"tests locked: REFUSED ({args.approved_by} cannot approve a drop: name reviewer-agent, "
              "security-reviewer-agent, verifier-agent or person:[name])")
        return 1
    held, real = data["tasks"].get(args.task, {}).get("files", {}), () if args.folder else tracked_at(args.repo)
    problems = [f"{name} is not locked by {args.task}" for name in args.drop if name not in held]
    problems += [f"{name} is not build output: only build output can be dropped, and a wrongly locked real file "
                 "needs a person" for name in args.drop if name in held and not is_build_output(name, tracked=real)]
    if problems:
        print(f"tests locked: REFUSED ({len(problems)} drop(s) not allowed)")
        for problem in problems:
            print(f"- {problem}")
        return 1
    for name in args.drop:
        data["changes"].append({"task": args.task, "file": name, "from": held.pop(name), "dropped": True,
                                "reason": args.reason, "approved_by": args.approved_by})
    return None


def approved_corrections(project_dir):
    """Return {file: [(from, to)]} for the approved changes any spec folder's lock records."""
    found = {}
    folder = os.path.abspath(project_dir) if split_of(project_dir) else os.path.dirname(os.path.abspath(project_dir))
    for name in spec_names(project_dir):
        path = lock_path(os.path.join(folder, name))
        try:
            data = parse_lock(read_text(path)) if records_looked.there(path) else None
        except (InvalidLock, UnicodeDecodeError):
            continue
        for change in data["changes"] if data else []:
            if "to" in change and change["reason"] and change["approved_by"] and approver(change["approved_by"]):
                found.setdefault(change["file"], []).append((change["from"], change["to"]))
    return found


def accepted_hashes(held, corrections):
    """Return the hashes a project-locked file may have: the one held, and what approved corrections lead to."""
    accepted = {held}
    while True:
        more = {end for start, end in corrections if start in accepted} - accepted
        if not more:
            return accepted
        accepted |= more
