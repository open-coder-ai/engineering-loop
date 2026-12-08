"""Grade the order of recorded events in one run log against a small spec of ordered steps; no model judges."""
import argparse
import json
import os
import sys

import collect_run_summary
from loop_md import console_replace, read_text, stop

PER = ("task",)
MATCH_KEYS = ("kind",) + collect_run_summary.FIELDS
STEP_KEYS = {"id", "first", "then", "per", "after", "unread", "why"}
BUILD_AGENTS = ["implementer-agent", "builder-agent"]
DEFAULT_SPEC = {"steps": [
    {"id": "spec-before-plan", "why": "an event of the spec stage comes before the first event of the plan stage",
     "first": {"stage": "spec"}, "then": {"stage": "plan"}},
    {"id": "red-before-implementation", "per": "task", "after": ["spec-before-plan"],
     "why": "a red record of the task comes before the start of its implementer agent",
     "first": {"kind": "red"}, "then": {"kind": "start", "stage": "build", "agent": "implementer-agent"}},
    {"id": "review-after-build", "per": "task", "after": ["red-before-implementation"],
     "why": "a return of the task's implementer or builder agent comes before the start of its reviewer agent",
     "first": {"kind": "agent", "stage": "build", "agent": BUILD_AGENTS},
     "then": {"kind": "start", "stage": "build", "agent": "reviewer-agent"}},
    {"id": "test-commit-before-implementation",
     "unread": "no run-log event records the tests commit; a 'task' event's commits come after the task"},
    {"id": "lock-before-implementation",
     "unread": "no run-log event records the tests lock; check_tests_locked.py writes tests-lock.json only"},
    {"id": "verify-on-stamped-commit",
     "unread": "verifier-agent events carry no commit; the stamped commit is in verify.md only"},
    {"id": "no-pull-request-before-record", "unread": "no run-log event records a pull request"},
]}


def spec_problem(spec):
    """Return why a spec of ordered steps is not usable, or '' when every step names only events the log holds."""
    steps = spec.get("steps") if isinstance(spec, dict) else None
    if not isinstance(steps, list) or not steps:
        return "the spec is an object with a non-empty 'steps' list"
    seen = {}
    for number, step in enumerate(steps, 1):
        if not isinstance(step, dict) or not isinstance(step.get("id"), str) or not step["id"]:
            return f"step {number} is not an object with an 'id'"
        name = step["id"]
        if name in seen:
            return f"step {name} is named twice"
        if set(step) - STEP_KEYS:
            return f"step {name} has unknown key(s): {', '.join(sorted(set(step) - STEP_KEYS))}"
        if "unread" in step:
            if not isinstance(step["unread"], str) or set(step) & {"first", "then", "per", "after"}:
                return f"step {name}: 'unread' is a reason, with no events, 'per' or 'after'"
            seen[name] = step
            continue
        for side in ("first", "then"):
            problem = matcher_problem(step.get(side))
            if problem:
                return f"step {name} '{side}': {problem}"
        if step.get("per", None) not in (None,) + PER:
            return f"step {name}: 'per' is one of {', '.join(PER)}"
        after = step.get("after", [])
        if not isinstance(after, list) or any(gate not in seen or "unread" in seen[gate] for gate in after):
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
        if not values or not all(isinstance(item, str) and item for item in values):
            return f"{key!r} is a string or a list of strings"
        if key == "kind" and set(values) - set(collect_run_summary.REQUIRED):
            return f"kind {sorted(set(values) - set(collect_run_summary.REQUIRED))[0]!r} is not recorded"
        if key == "stage" and set(values) - set(collect_run_summary.STAGES):
            return f"stage {sorted(set(values) - set(collect_run_summary.STAGES))[0]!r} is not a stage"
    return ""


def read_events(path):
    """Return ([(line number, event)], [unread line text]) from a run log; stop when the file cannot be read."""
    try:
        text = read_text(path)
    except UnicodeDecodeError:
        stop(f"cannot check {path}: it is not UTF-8")
    events, unread = [], []
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        if not isinstance(event, dict) or event.get("kind") not in collect_run_summary.REQUIRED:
            unread.append(f"line {number}: not an event 'record' writes: {line[:80]!r}")
            continue
        events.append((number, event))
    return events, unread


def matches(event, matcher, task):
    """Return whether an event has every field the matcher names (and the task, for a per-task step)."""
    if task is not None and event.get("task") != task:
        return False
    for key, value in matcher.items():
        if event.get(key) not in (value if isinstance(value, list) else [value]):
            return False
    return True


def shown(number, event):
    """Return 'line N kind stage agent task' for an event."""
    parts = [event.get(name) for name in ("kind", "stage", "agent", "task")]
    return f"line {number} " + " ".join(str(part) for part in parts if part)


def wanted(matcher, task):
    """Return a matcher in words, for a missing event."""
    words = " or ".join(matcher["kind"]) if isinstance(matcher.get("kind"), list) else matcher.get("kind", "event")
    rest = [" or ".join(value) if isinstance(value, list) else value
            for key, value in matcher.items() if key != "kind"]
    return " ".join([words, *rest, *([task] if task else [])])


def grade_one(step, events, task):
    """Return (outcome, proof) for one step, over the whole log or one task's events."""
    firsts = [(n, e) for n, e in events if matches(e, step["first"], task)]
    thens = [(n, e) for n, e in events if matches(e, step["then"], task)]
    if not thens:
        return "not reached", f"no {wanted(step['then'], task)}"
    then = thens[0]
    before = [item for item in firsts if item[0] < then[0]]
    if before:
        return "followed", f"{shown(*before[-1])}; {shown(*then)}"
    if firsts:
        return "NOT followed", f"out of order: {shown(*then)} comes before {shown(*firsts[0])}"
    return "NOT followed", f"missing: no {wanted(step['first'], task)} before {shown(*then)}"


def grade(spec, events):
    """Return rows (step id, task or None, outcome, proof); a step whose gate step was not followed is not counted."""
    rows, failed = [], set()
    tasks = sorted({e["task"] for _, e in events if isinstance(e.get("task"), str)})
    for step in spec["steps"]:
        if "unread" in step:
            rows.append((step["id"], None, "cannot read", step["unread"]))
            continue
        for task in (tasks if step.get("per") == "task" else [None]):
            if step.get("per") == "task" and not any(matches(e, step[side], task) for _, e in events
                                                     for side in ("first", "then")):
                continue
            gates = [gate for gate in step.get("after", []) if (gate, None) in failed or (gate, task) in failed
                     or (task is None and any(name == gate for name, _ in failed))]
            if gates:
                rows.append((step["id"], task, "not counted", f"its gate step {gates[0]} was not followed"))
                failed.add((step["id"], task))
                continue
            outcome, proof = grade_one(step, events, task)
            if outcome == "NOT followed":
                failed.add((step["id"], task))
            rows.append((step["id"], task, outcome, proof))
    return rows


def load_spec(path):
    """Return the spec from a JSON file, or the built-in one; stop when it is not usable."""
    if path is None:
        return DEFAULT_SPEC
    try:
        spec = json.loads(read_text(path))
    except (ValueError, UnicodeDecodeError) as error:
        stop(f"cannot read the spec {path}: {error}")
    problem = spec_problem(spec)
    if problem:
        stop(f"spec {path}: {problem}")
    return spec


def main(argv=None):
    """Print each step as followed or not, with its two events; exit 1 when one is not, or a line is unread."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", nargs="?", help="a run-log.jsonl, or a spec folder holding .run/run-log.jsonl")
    parser.add_argument("--spec", help="a JSON spec of ordered steps (default: the built-in one, see --print-spec)")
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
    print(f"run order: {len(events)} event(s) read, {len(unread)} line(s) unread, from {path}")
    for line in unread:
        print(f"- unread: {line}")
    for name, task, outcome, proof in rows:
        print(f"- {name}{' ' + task if task else ''}: {outcome} ({proof})")
    counts = {}
    for _, _, outcome, _ in rows:
        counts[outcome] = counts.get(outcome, 0) + 1
    order = ("followed", "NOT followed", "not counted", "not reached", "cannot read")
    print("run order: " + ", ".join(f"{counts.get(name, 0)} {name}" for name in order)
          + (f"; incomplete: {len(unread)} line(s) unread" if unread else ""))
    return 1 if counts.get("NOT followed") or counts.get("not counted") or unread else 0


if __name__ == "__main__":
    sys.exit(main())
