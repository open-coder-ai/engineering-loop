"""Grade the order of recorded events in one run log against a small spec of ordered steps; no model judges.

Usage: run_order.py LOG [--spec FILE] [--repo REPO [--rev REV] [--spec-folder DIR]] | run_order.py --print-spec
LOG is a run-log.jsonl, or a spec folder holding .run/run-log.jsonl. The built-in spec is run_order.json.
With --repo (the production repo) four more steps are read from where they already are, none from a new log event:
the tests commit (the '[nnn] T[nn] tests:' commit in the history of REV, default HEAD; small path), the tests lock (the
first commit of the specs repo that holds the task in tests-lock.json), the commit verify ran on (the 'Commit verified:'
line of verify.md: it holds every task commit and is in the history of REV) and the pull request (the number in the
Result line of run-summary.md, which must come after the first commit of verify.md). The spec folder is the one that
holds the log's .run, or --spec-folder. The log's time is to the minute: a record is ordered against an event by
whole minutes, and the same minute is taken as in order (best-effort); author and committer time that disagree are
UNREADABLE. Without --repo those four steps are UNREADABLE as before.
See run_order_git.py.

Output, one line each, every value taken from the log escaped (one event, one line):
  run order: <E> event(s) read, <U> line(s) unread, from <path>
  - unread: line <N>: <reason>
  - <step>[ <task>]: <OUTCOME> (<proof>)
  run order: <n> FOLLOWED, <n> BROKEN, <n> GATED, <n> UNREACHED, <n> UNREADABLE (<p> no-red)
             [; incomplete: <U> line(s) unread]
OUTCOME is one of five tokens, none a part of another:
  FOLLOWED    every occurrence of the step is in order; the proof names the last pair of events
  BROKEN      an occurrence is out of order or its earlier event is missing; the proof names the first such one
  GATED       in order by its own events, but a gate step ('after') is BROKEN, so it is not counted
  UNREACHED   the log holds no occurrence of the step's later event (the run stopped before it)
  UNREADABLE  the log cannot show the step: no event records it, an event names no task, an occurrence has no
              red before it and none later from the same tests, or the tests were rewritten (a test-author
              start) after the task's last red and no new red came before it (<p> no-red counts these rows)
A value from the log that is not short and plain prints as %<percent-encoded start>~<8 hex of its sha256>.
Limits, by the log: a task with no red at all is UNREADABLE, never BROKEN, because a task of pin tests records no red
and the log has no pin field (plan.md and test-notes.md hold it). No gap or resume asks for
a new red; but tests rewritten (a test-author start) after the last red leave the next implementer start UNREADABLE,
never FOLLOWED or BROKEN, because the log cannot show which tests it met. On the small path a builder
run before the first red is UNREADABLE, never BROKEN, because the builder writes and may repair its tests then and
the skill is silent on it.
Exit 0: no BROKEN, no GATED, no unread line, and at least one event; 1: otherwise; 2: the log or spec cannot be read.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import urllib.parse

import collect_run_summary
import run_order_git
from loop_md import console_replace, read_text, stop

SPEC_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_order.json")
PER = ("task",)
MATCH_KEYS = ("kind",) + collect_run_summary.FIELDS
MATCHERS = ("first", "then", "applies", "since", "first_after", "then_after", "closed", "renew")
STEP_KEYS = {"id", "per", "after", "unread", "why", "none", "late", "stale", "record"} | set(MATCHERS)
LATE = ("BROKEN", "UNREADABLE")
OUTCOMES = ("FOLLOWED", "BROKEN", "GATED", "UNREACHED", "UNREADABLE")
SAFE = re.compile(r"[A-Za-z0-9_.:/@+-]{1,80}")
BUILD_RUN = ("start", "agent", "cancelled")


def spec_problem(spec):
    """Return why a spec of ordered steps is not usable, or '' when every step names only events the log holds."""
    steps = spec.get("steps") if isinstance(spec, dict) else None
    if not isinstance(steps, list) or not steps:
        return "the spec is an object with a non-empty 'steps' list"
    seen = {}
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("id"), str) or not SAFE.fullmatch(step["id"]):
            return f"step {number} is not an object with an 'id' of letters, digits and -_.:/@+"
        name = step["id"]
        if name in seen:
            return f"step {name} is named twice"
        if set(step) - STEP_KEYS:
            return f"step {name} has unknown key(s): {', '.join(sorted(map(str, set(step) - STEP_KEYS)))}"
        if any(not isinstance(step.get(key, ""), str) or not step.get(key, "").isprintable()
               for key in ("why", "none", "unread", "stale")):
            return f"step {name}: 'why', 'none' and 'unread' are one line of text"
        if "unread" in step:
            if set(step) - {"id", "why", "unread", "record", "after"} or ("after" in step and "record" not in step):
                return f"step {name}: 'unread' is a reason, with no events or 'per'; 'after' only with 'record'"
            if "record" in step and step["record"] not in run_order_git.RECORDS:
                return f"step {name}: 'record' is one of {', '.join(run_order_git.RECORDS)}"
            if any(not isinstance(gate, str) or gate not in seen or "unread" in seen[gate]
                   for gate in (step.get("after") if isinstance(step.get("after", []), list) else [None])):
                return f"step {name}: 'after' lists earlier steps that are not 'unread'"
            seen[name] = step
            continue
        for key in MATCHERS:
            if key in step or key in ("first", "then"):
                problem = matcher_problem(step.get(key))
                if problem:
                    return f"step {name} '{key}': {problem}"
        if step.get("late", "BROKEN") not in LATE or ("late" in step and "none" not in step):
            return f"step {name}: 'late' is BROKEN or UNREADABLE, and needs 'none'"
        if step.get("per") not in (None,) + PER:
            return f"step {name}: 'per' is one of {', '.join(PER)}"
        after = step.get("after", [])
        if not isinstance(after, list) or any(not isinstance(gate, str) or gate not in seen
                                              or "unread" in seen[gate] for gate in after):
            return f"step {name}: 'after' lists earlier steps that are not 'unread'"
        seen[name] = step
    return ""


def matcher_problem(matcher):
    """Return why an event matcher names something the run log never holds, or ''."""
    if not isinstance(matcher, dict) or not matcher:
        return "an object of event fields to match"
    for key, value in matcher.items():
        if key not in MATCH_KEYS:
            return f"{key!r} is not a run-log field"
        values = value if isinstance(value, list) else [value]
        if not values or not all(isinstance(item, str) and SAFE.fullmatch(item) for item in values):
            return f"{key!r} is a plain string or a list of them"
        if key == "kind" and set(values) - set(collect_run_summary.REQUIRED):
            return f"kind {sorted(set(values) - set(collect_run_summary.REQUIRED))[0]!r} is not recorded"
        if key == "stage" and set(values) - set(collect_run_summary.STAGES):
            return f"stage {sorted(set(values) - set(collect_run_summary.STAGES))[0]!r} is not a stage"
    return ""


def esc(value):
    """Return a value from the log as one token: as it is when short and plain, else percent-encoded with a hash.

    The encoded form holds only letters, digits, '_.-~%', so no value can print a space, ':' or '(' of the grammar.
    """
    text = value if isinstance(value, str) else f"<{type(value).__name__}>"
    if SAFE.fullmatch(text):
        return text
    digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    return "%" + urllib.parse.quote(text[:60], safe="", errors="backslashreplace") + "~" + digest


def esc_path(path):
    """Return a path as given when it is printable ASCII, else its ascii() form."""
    return path if path.isascii() and path.isprintable() else ascii(path)


def read_events(path):
    """Return ([(line number, event)], [unread line text]) from a run log; stop when the file cannot be read."""
    try:
        text = read_text(path)
    except UnicodeDecodeError:
        stop(f"cannot check {esc_path(path)}: it is not UTF-8")
    events, unread = [], []
    for number, line in enumerate(text.removeprefix("﻿").split("\n"), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            event = None
        if (not isinstance(event, dict) or not isinstance(event.get("kind"), str)
                or event["kind"] not in collect_run_summary.REQUIRED or not isinstance(event.get("task", ""), str)):
            unread.append(f"line {number}: not an event 'record' writes: {ascii(line[:80])}")
            continue
        events.append((number, event))
    return events, unread


def matches(event, matcher):
    """Return whether an event has every field the matcher names."""
    if not matcher:
        return False
    for key, value in matcher.items():
        if event.get(key) not in (value if isinstance(value, list) else [value]):
            return False
    return True


def shown(number, event):
    """Return 'line N kind stage agent task' for an event, each value escaped."""
    parts = [event.get(name) for name in ("kind", "stage", "agent", "task")]
    return f"line {number} " + " ".join(esc(part) for part in parts if part is not None)


def wanted(matcher):
    """Return a matcher in words, for a missing event."""
    return " ".join(" or ".join(value) if isinstance(value, list) else value for value in matcher.values())


def grade_one(step, events):
    """Return (outcome, proof) for one step over one group of events, every occurrence of 'then' graded in one pass.

    With 'none', an occurrence with no 'first' before it waits: a 'first' that comes later, with no 'renew' event
    between, makes it 'late' (BROKEN unless the step says UNREADABLE); a 'renew' event or the end leaves it unreadable.
    """
    candidate, since, open_runs, open_count = None, None, {}, 0
    seen = {"first_after": False, "then_after": False}
    occurrences, bad, first_bad, last_good, unreadable, waiting = 0, 0, None, None, 0, []
    stale, stale_count = False, 0  # with 'stale': a 'renew' event after the last 'first' leaves that 'first' in doubt
    for number, event in events:
        if matches(event, step.get("since")):  # a restart: the earlier events no longer count
            since, candidate, seen["first_after"], seen["then_after"] = (number, event), None, False, False
        if matches(event, step["then"]) and ("then_after" not in step or seen["then_after"]):
            occurrences += 1
            problem = ""
            if candidate is None and "none" in step:
                waiting.append((number, event))
            elif stale and "stale" in step:
                stale_count += 1
            elif candidate is None:
                problem = f"missing: no {wanted(step['first'])}" + (f" since {shown(*since)}" if since else "")
                problem += f" before {shown(number, event)}"
            elif open_count:
                if first_bad is None:
                    running = min(runs[0] for runs in open_runs.values() if runs)
                    problem = f"{shown(*running)} has no return before {shown(number, event)}"
                else:
                    problem = "a build agent still running"
            if problem:
                bad += 1
                first_bad = first_bad or problem
            elif candidate is not None:
                last_good = (candidate, (number, event))
        if matches(event, step.get("closed")) and event["kind"] in BUILD_RUN:
            runs = open_runs.setdefault(str(event.get("agent")), [])
            if event["kind"] == "start":
                runs.append((number, event))
                open_count += 1
            elif runs:
                runs.pop(0)
                open_count -= 1
        if matches(event, step.get("renew")):
            unreadable, waiting = unreadable + len(waiting), []
            stale = candidate is not None
        if matches(event, step["first"]):
            if waiting and step.get("late", "BROKEN") == "BROKEN":
                bad += len(waiting)
                first_bad = first_bad or (f"out of order: no {wanted(step['first'])} before {shown(*waiting[0])}; "
                                          f"{shown(number, event)} comes after it")
            elif waiting:
                unreadable += len(waiting)
            waiting, stale = [], False
            if "first_after" not in step or seen["first_after"]:
                candidate = (number, event)
        for key in ("first_after", "then_after"):
            if matches(event, step.get(key)):
                seen[key] = True
    unreadable += len(waiting)
    if not occurrences:
        return "UNREACHED", f"no {wanted(step['then'])}"
    if bad:
        return "BROKEN", f"{bad} of {occurrences} occurrence(s); first: {first_bad}"
    no_first = f"with no {wanted(step['first'])} before them: {step.get('none')}"
    rewritten = f"after a {wanted(step.get('renew') or {})} that follows the last {wanted(step['first'])}: " \
                f"{step.get('stale')}"
    if unreadable and stale_count:
        return "UNREADABLE", (f"{unreadable + stale_count} of {occurrences} occurrence(s): {unreadable} {no_first}; "
                              f"{stale_count} {rewritten}")
    if unreadable or stale_count:
        return "UNREADABLE", f"{unreadable or stale_count} of {occurrences} occurrence(s) " \
                             f"{no_first if unreadable else rewritten}"
    return "FOLLOWED", f"{occurrences} occurrence(s); last: {shown(*last_good[0])}; {shown(*last_good[1])}"


def by_task(events):
    """Return ({task: its events in order}, [task-less build-run events]); with one task, those events are its own."""
    tasks = {event["task"] for _, event in events if event.get("task")}
    groups, loose = {task: [] for task in sorted(tasks)}, []
    for number, event in events:
        task = event.get("task")
        if not task and event["kind"] in BUILD_RUN and event.get("stage") == "build":
            if len(tasks) != 1:
                loose.append((number, event))
                continue
            task = next(iter(tasks))
        if task:
            groups[task].append((number, event))
    return groups, loose


def grade(spec, events, records=None):
    """Return rows (step id, task or None, outcome, proof); a step in order whose gate step is BROKEN is GATED.

    A step with a 'record' is read from git and the spec folder through records (run_order_git.Records); with none it
    is UNREADABLE for the reason the step gives.
    """
    rows, broken = [], set()
    groups, loose = by_task(events)
    if loose:
        rows.append(("events-without-task", None, "UNREADABLE",
                     f"{len(loose)} build agent event(s) name no task, first {shown(*loose[0])}"))
    for step in spec["steps"]:
        if "unread" in step and not ("record" in step and records):
            rows.append((step["id"], None, "UNREADABLE", step["unread"]))
            continue
        if "record" in step:
            results = records.grade(step["record"], events, groups)
        else:
            per_task = step.get("per") == "task"
            results = [(task, *grade_one(step, group)) for task, group in (groups.items() if per_task
                                                                         else [(None, events)])
                       if "applies" not in step or any(matches(event, step["applies"]) for _, event in group)]
        for task, outcome, proof in results:
            gates = [gate for gate in step.get("after", []) if (gate, None) in broken or (gate, task) in broken
                     or (task is None and any(name == gate for name, _ in broken))]
            if outcome == "FOLLOWED" and gates:
                outcome, proof = "GATED", f"its gate step {gates[0]} failed; its own events: {proof}"
            if outcome == "BROKEN":
                broken.add((step["id"], task))
            rows.append((step["id"], task, outcome, proof))
    return rows


def waits(spec):
    """Return the ids of the steps whose occurrences may wait for a red ('none'): their UNREADABLE rows are no-red."""
    return {step["id"] for step in spec["steps"] if "none" in step}


def load_spec(path):
    """Return the spec from a JSON file (default: run_order.json beside this script); stop when it is not usable."""
    path = path or SPEC_FILE
    try:
        spec = json.loads(read_text(path))
    except (ValueError, RecursionError) as error:
        stop(f"cannot read the spec {esc_path(path)}: {type(error).__name__}")
    problem = spec_problem(spec)
    if problem:
        stop(f"spec {esc_path(path)}: {problem}")
    return spec


def main(argv=None):
    """Print each step of the spec with its outcome and proof; exit as the module docstring says."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log", nargs="?", help="a run-log.jsonl, or a spec folder holding .run/run-log.jsonl")
    parser.add_argument("--spec", help="a JSON spec of ordered steps (default: run_order.json, see --print-spec)")
    parser.add_argument("--repo", help="the production repo: reads the tests commit, lock, verify stamp, pull request")
    parser.add_argument("--rev", help="with --repo: the branch or commit whose history is read (default HEAD)")
    parser.add_argument("--spec-folder", help="with --repo: the spec folder (default: the one holding the log's .run)")
    parser.add_argument("--print-spec", action="store_true", help="print the spec and grade nothing")
    args = parser.parse_args(argv)
    spec = load_spec(args.spec)
    if args.print_spec:
        print(json.dumps(spec, indent=1))
        return 0
    if not args.log:
        stop("give a run log, or a spec folder")
    path = collect_run_summary.log_path(args.log) if os.path.isdir(args.log) else args.log
    if not os.path.exists(path):
        stop(f"cannot read {esc_path(path)}: no such file")
    events, unread = read_events(path)
    records = None
    if args.repo:
        if not os.path.isdir(args.repo):
            stop(f"cannot read {esc_path(args.repo)}: no such folder")
        folder = args.spec_folder or (os.path.dirname(os.path.dirname(os.path.abspath(path)))
                                      if os.path.basename(os.path.dirname(os.path.abspath(path))) == ".run" else None)
        records = run_order_git.Records(args.repo, args.rev, folder, esc, shown)
    rows = grade(spec, events, records)
    print(f"run order: {len(events)} event(s) read, {len(unread)} line(s) unread, from {esc_path(path)}")
    for line in unread:
        print(f"- unread: {line}")
    for name, task, outcome, proof in rows:
        print(f"- {name}{' ' + esc(task) if task else ''}: {outcome} ({proof})")
    counts = {name: sum(1 for row in rows if row[2] == name) for name in OUTCOMES}
    no_first = sum(1 for name, _, outcome, _ in rows if outcome == "UNREADABLE" and name in waits(spec))
    print("run order: " + ", ".join(f"{counts[name]} {name}" for name in OUTCOMES)
          + f" ({no_first} no-red)" + (f"; incomplete: {len(unread)} line(s) unread" if unread else ""))
    return 1 if counts["BROKEN"] or counts["GATED"] or unread or not events else 0


if __name__ == "__main__":
    sys.exit(main())
