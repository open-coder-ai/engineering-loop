"""Grade the order of recorded events in one run log against a small spec of ordered steps; no model judges.

Usage: run_order.py LOG [--spec FILE] | run_order.py --print-spec
LOG is a run-log.jsonl, or a spec folder holding .run/run-log.jsonl. The built-in spec is run_order.json.

Output, one line each, every value taken from the log escaped (one event, one line):
  run order: <E> event(s) read, <U> line(s) unread, from <path>
  - unread: line <N>: <reason>
  - <step>[ <task>]: <OUTCOME> (<proof>)
  run order: <n> FOLLOWED, <n> BROKEN, <n> GATED, <n> UNREACHED, <n> UNREADABLE[; incomplete: <U> line(s) unread]
OUTCOME is one of five tokens, none a part of another:
  FOLLOWED    every occurrence of the step is in order; the proof names the last pair of events
  BROKEN      an occurrence is out of order or its earlier event is missing; the proof names the first such one
  GATED       in order by its own events, but a gate step ('after') is BROKEN, so it is not counted
  UNREACHED   the log holds no occurrence of the step's later event (the run stopped before it)
  UNREADABLE  the log cannot show the step (no event records it, or an event names no task)
Exit 0: no BROKEN, no GATED, no unread line, and at least one event; 1: otherwise; 2: the log or spec cannot be read.
"""
import argparse
import json
import os
import re
import sys

import collect_run_summary
from loop_md import console_replace, read_text, stop

SPEC_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_order.json")
PER = ("task",)
MATCH_KEYS = ("kind",) + collect_run_summary.FIELDS
MATCHERS = ("first", "then", "applies", "since", "first_after", "then_after", "closed")
STEP_KEYS = {"id", "per", "after", "unread", "why", "none"} | set(MATCHERS)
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
               for key in ("why", "none", "unread")):
            return f"step {name}: 'why', 'none' and 'unread' are one line of text"
        if "unread" in step:
            if set(step) - {"id", "why", "unread"}:
                return f"step {name}: 'unread' is a reason, with no events, 'per' or 'after'"
            seen[name] = step
            continue
        for key in MATCHERS:
            if key in step or key in ("first", "then"):
                problem = matcher_problem(step.get(key))
                if problem:
                    return f"step {name} '{key}': {problem}"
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
    """Return a value from the log as one safe token: plain when it is short and plain, else its ascii() form."""
    text = value if isinstance(value, str) else f"<{type(value).__name__}>"
    return text if SAFE.fullmatch(text) else ascii(text[:80])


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
    """Return (outcome, proof) for one step over one group of events, every occurrence of 'then' graded in one pass."""
    candidate, since, open_runs, seen = None, None, {}, {"first_after": False, "then_after": False, "first": False}
    occurrences, bad, first_bad, last_good, later = 0, 0, None, None, None
    for number, event in events:
        if matches(event, step.get("since")):  # a restart: the earlier events no longer count
            since, candidate, seen["first_after"], seen["then_after"] = (number, event), None, False, False
        if matches(event, step["then"]) and ("then_after" not in step or seen["then_after"]):
            occurrences += 1
            running = [item for runs in open_runs.values() for item in runs]
            problem = ""
            if candidate is None:
                problem = f"missing: no {wanted(step['first'])}" + (f" since {shown(*since)}" if since else "")
                problem += f" before {shown(number, event)}"
            elif running:
                problem = f"{shown(*running[0])} has no return before {shown(number, event)}"
            if problem:
                bad += 1
                first_bad = first_bad or problem
            else:
                last_good = f"{shown(*candidate)}; {shown(number, event)}"
        if matches(event, step.get("closed")) and event["kind"] in BUILD_RUN:
            runs = open_runs.setdefault(str(event.get("agent")), [])
            if event["kind"] == "start":
                runs.append((number, event))
            elif runs:
                runs.pop(0)
        if matches(event, step["first"]):
            seen["first"] = True
            later = later or ((number, event) if first_bad and first_bad.startswith("missing") else None)
            if "first_after" not in step or seen["first_after"]:
                candidate = (number, event)
        for key in ("first_after", "then_after"):
            if matches(event, step.get(key)):
                seen[key] = True
    if not occurrences:
        return "UNREACHED", f"no {wanted(step['then'])}"
    if bad and "none" in step and not seen["first"]:
        return "UNREADABLE", step["none"]
    if bad:
        order = f"; out of order: {shown(*later)} comes after it" if later else ""
        return "BROKEN", f"{bad} of {occurrences} occurrence(s); first: {first_bad}{order}"
    return "FOLLOWED", f"{occurrences} occurrence(s); last: {last_good}"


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


def grade(spec, events):
    """Return rows (step id, task or None, outcome, proof); a step in order whose gate step is BROKEN is GATED."""
    rows, broken = [], set()
    groups, loose = by_task(events)
    if loose:
        rows.append(("events-without-task", None, "UNREADABLE",
                     f"{len(loose)} build agent event(s) name no task, first {shown(*loose[0])}"))
    for step in spec["steps"]:
        if "unread" in step:
            rows.append((step["id"], None, "UNREADABLE", step["unread"]))
            continue
        per_task = step.get("per") == "task"
        for task, group in (groups.items() if per_task else [(None, events)]):
            if "applies" in step and not any(matches(event, step["applies"]) for _, event in group):
                continue
            outcome, proof = grade_one(step, group)
            gates = [gate for gate in step.get("after", []) if (gate, None) in broken or (gate, task) in broken
                     or (task is None and any(name == gate for name, _ in broken))]
            if outcome == "FOLLOWED" and gates:
                outcome, proof = "GATED", f"its gate step {gates[0]} is BROKEN; its own events: {proof}"
            if outcome == "BROKEN":
                broken.add((step["id"], task))
            rows.append((step["id"], task, outcome, proof))
    return rows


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
    parser.add_argument("--print-spec", action="store_true", help="print the spec and grade nothing")
    args = parser.parse_args(argv)
    spec = load_spec(args.spec)
    if args.print_spec:
        print(json.dumps(spec, indent=1))
        return 0
    if not args.log:
        stop("give a run log, or a spec folder")
    path = collect_run_summary.log_path(args.log) if os.path.isdir(args.log) else args.log
    events, unread = read_events(path)
    rows = grade(spec, events)
    print(f"run order: {len(events)} event(s) read, {len(unread)} line(s) unread, from {esc_path(path)}")
    for line in unread:
        print(f"- unread: {line}")
    for name, task, outcome, proof in rows:
        print(f"- {name}{' ' + esc(task) if task else ''}: {outcome} ({proof})")
    counts = {name: sum(1 for row in rows if row[2] == name) for name in OUTCOMES}
    print("run order: " + ", ".join(f"{counts[name]} {name}" for name in OUTCOMES)
          + (f"; incomplete: {len(unread)} line(s) unread" if unread else ""))
    return 1 if counts["BROKEN"] or counts["GATED"] or unread or not events else 0


if __name__ == "__main__":
    sys.exit(main())
