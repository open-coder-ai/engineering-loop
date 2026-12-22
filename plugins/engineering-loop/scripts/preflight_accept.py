"""A person's step: accept one named preflight fail of one approved split; and the reader that applies it.

`preflight_accept.py accept-check SPLIT --check N --by NAME --reason TEXT` is a person's step (person_step.STEPS): in
an agent's shell it runs only on the app's permission prompt grant. It records, in the loop's home (never in the split
folder, which the approval hashes), that NAME accepted check N for the split as it is approved now, and why. The
record names the approval's content, so a changed approval voids it. Only the checks of the machine can be accepted
(ACCEPTABLE); the approval, the guardrails, the sensitive paths and the budget never can. `preflight.py` then passes
that check as "accepted by NAME: REASON" and still fails on every other check.
"""
import argparse
import os
import re
import sys

import close_review
import interpreter
import loop_paths
import person_step
from check_backlog_scope import agent_signal
from loop_md import console_replace

ACCEPTABLE = {7: "outside programs", 8: "keys", 11: "agent probe"}
KEY = "preflight"  # in the accept record of the loop's home, beside the close review's rows
APPROVAL = "approval.json"
LIMIT = 300
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
HERE = os.path.dirname(os.path.abspath(__file__))


def approval_of(folder):
    """Return the content hash of the split's approval, or None when it holds none or cannot be read."""
    try:
        return loop_paths.approved_content(os.path.join(folder, APPROVAL))
    except loop_paths.NotSet:
        return None


def rows_of(held, folder):
    """Return the accepted checks held for a folder, [] when there are none."""
    rows = (held.get(KEY) or {}).get(os.path.realpath(folder))
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def accepted(folder, number):
    """Return {"by", "reason"} when a person accepted check `number` for this split's current approval, else None."""
    content = approval_of(folder)
    try:
        held = close_review.held_record()
    except SystemExit:
        return None  # an unreadable record accepts nothing
    for row in rows_of(held, folder):
        if content and row.get("check") == number and row.get("approval") == content and row.get("by"):
            return {"by": row["by"], "reason": row.get("reason", "")}
    return None


def hint(folder, number):
    """Return the line that tells a person how to accept a failed check."""
    script = os.path.join(HERE, "preflight_accept.py")
    command = interpreter.script_command(script, "accept-check", interpreter.path_word(folder),
                                         f"--check {number} --by <name> --reason <why>")
    return (f"hint: check {number} ({ACCEPTABLE[number]}) can be accepted for this split by a person, at the app's "
            f"permission prompt: {command}")


def apply(ctx, number, status, message):
    """Return (status, message, hint) for a check's result: a fail a person accepted passes, and says so."""
    if status != "fail" or number not in ACCEPTABLE:
        return status, message, None
    found = accepted(ctx["folder"], number)
    if found is None:
        return status, message, hint(ctx["folder"], number)
    return "pass", f"accepted by {found['by']}: {found['reason']} (it fails: {message})", None


def accept(args, argv):
    """A person's step: record one accepted check with its reason; return the exit code."""
    signal = agent_signal()
    if signal:
        why = person_step.use_grant("preflight_accept.py", argv)
        if why:
            print(person_step.refusal("accept-check", signal, why))
            return 1
    problem = refusal(args)
    if problem:
        print(f"accept-check: REFUSED, nothing recorded: {problem}")
        return 2
    folder, content = os.path.realpath(args.split), approval_of(args.split)
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):  # read, change and write under one lock
        held = close_review.held_record()
        rows = [row for row in rows_of(held, folder) if row.get("check") != args.check]
        rows.append({"check": args.check, "approval": content, "by": args.by.strip(), "reason": args.reason.strip(),
                     "at": loop_paths.utc_now()})
        held.setdefault(KEY, {})[folder] = rows
        person_step.write_file(close_review.accept_path(), held, close_review.ACCEPT_NAME)
    print(f"accept-check: recorded check {args.check} ({ACCEPTABLE[args.check]}) of {folder} for the approval "
          f"{content[:12]}, accepted by {args.by.strip()}")
    return 0


def refusal(args):
    """Return why a request cannot be recorded, or None."""
    if args.check not in ACCEPTABLE:
        return (f"check {args.check} cannot be accepted; only {', '.join(f'{n} ({w})' for n, w in ACCEPTABLE.items())} "
                "can: the others protect what the person approved")
    if not os.path.isdir(args.split) or approval_of(args.split) is None:
        return f"{args.split} is not an approved split folder (it has no readable {APPROVAL})"
    for flag, value in (("--by", args.by), ("--reason", args.reason)):
        if not value.strip():
            return f"{flag} is empty: name who accepts it and why"
        if CONTROL.search(value) or len(value) > LIMIT:
            return f"{flag} must be plain text of at most {LIMIT} characters"
    return None


def main(argv=None):
    """Run accept-check."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("accept-check")
    command.add_argument("split", help="the approved split folder")
    command.add_argument("--check", required=True, type=int, help="the number of the failed preflight check")
    command.add_argument("--by", default="", help="the name of the person accepting it")
    command.add_argument("--reason", default="", help="why a person accepts it")
    return accept(parser.parse_args(argv), argv)


if __name__ == "__main__":
    sys.exit(main())
