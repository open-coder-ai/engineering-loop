"""The close-time security review's stop: `check` names each open blocking row; `accept-finding` is a person's step.

`check SPEC --head SHA` reads the run log for the latest `close-security-reviewer-agent` return that named this head,
checks its findings file with collect_run_summary.check_findings (the count recorded at `end` must still match) and
lists the blocking rows (blocking_lines) no person accepted for this head. Exit 0: none open. Exit 1: a row is open,
no review is recorded for the head, or the file no longer matches its recorded count. Exit 2: it cannot be read.
`accept-finding SPEC --head SHA --row DIGEST --reason TEXT` is a person's step (person_step.STEPS): in an agent's
shell it runs only on the app's permission prompt grant. It records the row's digest, the head and the reason in the
loop's home, never in the spec folder; a different head voids it.
"""
import argparse
import json
import os
import sys

import check_backlog
import close_witness
import collect_run_summary as crs
import gate_records
import interpreter
import loop_paths
import person_step
import records_step
from person_step_lock import record_text
from collect_run_summary_findings import round_family
from collect_run_summary_log import load, log_path
from gate_base import CannotCheck
from loop_md import console_replace, read_text, shown, stop

AGENT, TASK = close_witness.AGENT, close_witness.TASK
ACCEPT_NAME = gate_records.ACCEPT_RECORD  # in the loop's home


def accept_path():
    """Return the file in the loop's home that keeps the accepted rows."""
    return os.path.join(loop_paths.home(), ACCEPT_NAME)


def held_record():
    """Return the accept record, {} when none was written; stop when it is unreadable."""
    try:
        text = record_text(accept_path())
        held = {} if text is None else json.loads(text)
    except (OSError, ValueError, RecursionError) as error:
        stop(f"cannot read {ACCEPT_NAME} in the loop's home ({error}); a person fixes or removes it")
    return held if isinstance(held, dict) else stop(f"{ACCEPT_NAME} is not a record of accepted rows")


def accepted_rows(spec_dir):
    """Return {(head, row digest): reason} a person accepted in this spec folder; stop when the record is unreadable."""
    held = held_record()
    rows = held.get(os.path.realpath(spec_dir))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return {} if rows is None else stop(f"{ACCEPT_NAME} is not a record of accepted rows")
    return {(row.get("head"), row.get("digest")): row.get("reason") for row in rows}


def reviews(spec_dir, head):
    """Return [(the findings file's text, its path, its recorded counts)]: for each findings file family, its latest
    round's review of the head (the last recorded of a tie); [] when none. A family is the file name without -roundN,
    and round numbers compare only within one: a review saved under another name is not an earlier or later round."""
    returns = [event for event in crs.load_or_empty(spec_dir) if event["kind"] == "agent" and event.get("head") == head
               and event.get("agent") == AGENT and event.get("task") == TASK and event.get("read")]
    latest = {}
    for position, event in enumerate(returns):  # the log's order is the order of the returns
        family = round_family(event["read"])
        if family not in latest or (crs.round_number(event["read"]), position) >= latest[family][0]:
            latest[family] = ((crs.round_number(event["read"]), position), event)
    found = []
    for _, event in sorted(latest.values(), key=lambda item: item[0][1]):
        path = crs.findings_target(spec_dir, os.path.join(spec_dir, event["read"]))
        found.append((read_text(path), path, (event.get("blocking"), event.get("non_blocking"))))
    return found


def row_ids(rows):
    """Return [(id, row)]: a row's digest, and for the nth identical row (n from 2) the digest of "n:" and the row."""
    seen, found = {}, []
    for row in rows:
        seen[row] = seen.get(row, 0) + 1
        found.append((crs.digest(row if seen[row] == 1 else f"{seen[row]}:{row}"), row))
    return found


def open_rows(spec_dir, head):
    """Return ([(id, row)] open, why it cannot say or None); a row is open until a person accepts it for head."""
    found = reviews(spec_dir, head)
    if not found:
        return [], f"no close security review is recorded for head {head}"
    taken, rows = accepted_rows(spec_dir), {}
    import agent_seal_findings  # here: only a head with a review reads the seal
    if agent_seal_findings.required(spec_dir):
        said, why = agent_seal_findings.close_answer(spec_dir, head)
        if why:
            return [], why
        for ident, row in row_ids(crs.blocking_lines(said)):
            if (head, ident) not in taken:
                rows.setdefault(ident, row)
    for text, path, recorded in found:
        counts, message = crs.check_findings(crs.plain_count_line(text), path)
        if counts is None:
            stop(message)
        if counts != recorded:
            return [], f"{os.path.basename(path)} no longer matches the count recorded at end; a person reads it"
        for ident, row in row_ids(crs.blocking_lines(text)):
            if (head, ident) not in taken:
                rows.setdefault(ident, row)
    return list(rows.items()), None


def artefacts(spec_dir, events):
    """Return what shows a close review ran: a file under .run/handoff/close, a line of the agent, a person's accept."""
    close = os.path.join(spec_dir, ".run", "handoff", "close")
    found = list(os.listdir(close)) if os.path.isdir(close) else []
    found += [f"a {event['kind']} line of {AGENT}" for event in events if event.get("agent") == AGENT]
    accepted = held_record().get(os.path.realpath(spec_dir)) or []
    closing = any(not (isinstance(row, dict) and row.get("of") == "review") for row in accepted)
    return found + ["a row a person accepted"] * closing


def pr_findings(spec_dir, head):
    """Return the gate's `check pr` findings for a standalone run's close review of the full commit id head.

    The witness (close_witness: the begin of a review noted in the loop's home, which an agent cannot edit) says a
    review was begun. With it, a missing, empty or unreadable run log is "could not check" (the gate's CannotCheck,
    exit 2) and a log with no begin record is refused. Without it, a log with a begin, or with a trace of a review
    (artefacts) but no begin, is judged as follows; no witness and no log is not asked (no review was begun).
    A run that began one needs a review of this head: none recorded for it, a findings file that no longer matches
    its count, or an open blocking row is a finding. An unreadable findings file or accept record is exit 2.
    """
    try:
        witness = close_witness.begun(spec_dir)
        if not os.path.exists(log_path(spec_dir)) or not os.path.getsize(log_path(spec_dir)):
            if witness:
                raise ValueError("a close review was begun (noted in the loop's home) but the run log is missing")
            return []
        events = load(spec_dir)
        if not any(event["kind"] == "start" and event.get("agent") == AGENT and event.get("task") == TASK
                   for event in events):
            seen = (["the loop's home notes a begin"] if witness else []) + artefacts(spec_dir, events)
            return [(f"close review: no begin of a close review is recorded, but {', '.join(seen[:3])} show one ran. "
                     "Record it (begin), or a person reads the run folder.")] * bool(seen)
        forms = sorted({event.get("head") for event in events if event["kind"] == "agent" and event.get("read")
                        and event.get("agent") == AGENT and event.get("task") == TASK
                        and len(event.get("head") or "") >= 7 and head.startswith(event["head"])})
        if not forms:
            return [(f"close review: a close security review was begun but none is recorded for head {head[:12]}. "
                     "Run it for this head (ship step 5).")]
        found = []
        for form in forms:
            rows, why = open_rows(spec_dir, form)
            found += [f"close review: {why}."] * bool(why)
            found += [(f"close review: open blocking close finding {ident}: {shown(row)[:200]}. Fix it and review "
                       f"again, or a person runs {accept_step()} for the row.") for ident, row in rows]
        return found
    except (OSError, ValueError, TypeError, SystemExit) as error:
        raise CannotCheck("the close security review could not be read (run log, findings or accept record)") from error


def accept_step():
    """Return the command a person runs to accept one blocking close finding."""
    return interpreter.script_command(os.path.abspath(__file__), "accept-finding")


def check(args):
    """Return 1 and name each open blocking close finding for the head, or 0 when none is open."""
    rows, why = open_rows(args.spec_dir, args.head)
    if why:
        print(f"close_review: REFUSED, {why}")
        return 1
    for ident, row in rows:
        print(f"close_review: open blocking close finding {ident}: {shown(row)[:200]}")
    if rows:
        print(f"close_review: REFUSED, {len(rows)} open; fix them and review again, or a person runs "
              f"{accept_step()} for one row at a time")
        return 1
    print(f"close_review: pass, no open blocking close finding for head {args.head}")
    return 0


def accept(args, argv):
    """A person's step: accept one open blocking row for this head with a reason; return the exit code."""
    if not args.reason.strip():
        print("accept-finding: REFUSED, nothing recorded: --reason says why a person accepts this row")
        return 2
    import open_findings  # here: it imports this module
    rows, why = open_rows(args.spec_dir, args.head)
    of_review = args.row in {ident for ident, _, _ in open_findings.split_rows(args.spec_dir, args.head)[0]}
    if not of_review and (why or args.row not in {ident for ident, _ in rows}):
        print(f"accept-finding: REFUSED, nothing recorded: {args.row[:40]!r} is not an open blocking row of head "
              f"{args.head}" + (f" ({why})" if why else ""))
        return 2
    signal = check_backlog.agent_signal()  # the grant is spent only once the reason and the row are right
    if signal:
        why = person_step.use_grant("close_review.py", argv)
        if why:
            print(person_step.refusal("accept-finding", signal, why))
            return 1
    key = os.path.realpath(args.spec_dir)
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):  # read, change and write under one lock
        held = held_record()
        kind = {"of": "review"} if of_review else {}
        held.setdefault(key, []).append({"head": args.head, "digest": args.row, "reason": args.reason.strip(), **kind})
        person_step.write_file(accept_path(), held, ACCEPT_NAME)
    print(f"accept-finding: recorded row {args.row} for head {args.head}")
    return 0


def main(argv=None):
    """Run check or accept-finding."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "accept-finding"):
        command = commands.add_parser(name)
        command.add_argument("spec_dir", help="the spec folder (or project folder) holding .run/")
        command.add_argument("--head", required=True, type=crs.commit_id, help="the commit the review is for")
    person = commands.choices["accept-finding"]
    person.add_argument("--row", required=True, help="the open row's id, as check prints")
    person.add_argument("--reason", default="", help="why a person accepts it; accept-finding refuses without")
    args = parser.parse_args(argv)
    records_step.before(args.spec_dir)
    return check(args) if args.command == "check" else accept(args, argv)


if __name__ == "__main__":
    sys.exit(main())
