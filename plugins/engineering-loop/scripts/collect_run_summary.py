"""Record what happened in a run, and collect it into run-summary.md."""
import argparse
import datetime
import json
import os
import re
import sys

from loop_md import read_text, section, stop, table_rows

STAGES = ("spec", "plan", "build", "verify", "ship")
MODEL_GROUPS = {
    "explore": ("explorer-agent",),
    "write": ("planner-agent", "test-author-agent", "implementer-agent", "builder-agent"),
    "review": ("spec-critic-agent", "plan-challenger-agent", "reviewer-agent", "security-reviewer-agent",
               "verifier-agent"),
}
REQUIRED = {
    "start": ("stage", "agent"),
    "cancelled": ("stage", "agent"),
    "agent": ("stage", "agent"),
    "skip": ("stage", "agent", "why"),
    "fix-round": ("stage",),
    "stage": ("stage",),
    "refusal": ("policy", "agent", "where"),
    "task": ("task", "path", "declared", "actual"),
    "question": (),
    "guardrails": ("policies",),
}
COUNT_LINE = re.compile(r"^`?findings: (\d+) blocking, (\d+) non-blocking`?\.?$")
FINDING_ROW = re.compile(r"^\s*(?:[-*]\s+|\|\s*)?\**(blocking|non-blocking)\**\s*[:|]")
FIELDS = (
    "stage", "agent", "task", "why", "blocking", "non_blocking", "tokens", "wrong_report", "policy", "where",
    "rounds", "needed_person", "path", "declared", "actual", "commit", "policies", "count", "model",
)


def log_path(spec_dir):
    """Return the path of the run log inside the spec folder."""
    return os.path.join(spec_dir, ".run", "run-log.jsonl")


def record(args):
    """Append one event to the run log."""
    missing = [name for name in REQUIRED[args.kind] if getattr(args, name) is None]
    if missing:
        stop(f"{args.kind} needs: {', '.join('--' + name.replace('_', '-') for name in missing)}")
    event = {"kind": args.kind, "time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    event.update({name: getattr(args, name) for name in FIELDS if getattr(args, name) not in (None, False, [])})
    os.makedirs(os.path.dirname(log_path(args.spec_dir)), exist_ok=True)
    with open(log_path(args.spec_dir), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")
    print(f"recorded: {args.kind}")
    return 0


def load(spec_dir):
    """Return the events in the run log, or stop when a line is not an event."""
    events = []
    for number, line in enumerate(read_text(log_path(spec_dir)).splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            event["kind"]
        except (ValueError, KeyError, TypeError):
            stop(f"{log_path(spec_dir)} line {number} is not an event written by 'record'")
        events.append(event)
    return events


def tally(names):
    """Return 'name ×n' for each distinct name, in first-seen order."""
    counts = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    return ", ".join(f"{name} ×{count}" for name, count in counts.items())


def spend(runs):
    """Return the tokens measured for the agent runs, or 'unmeasured'."""
    measured = [run["tokens"] for run in runs if "tokens" in run]
    if not measured:
        return "unmeasured" if runs else ""
    text = f"{sum(measured):,} tokens"
    return text if len(measured) == len(runs) else f"{text} ({len(measured)} of {len(runs)} agent runs measured)"


def stage_row(stage, events):
    """Return the stage table row for one stage."""
    mine = [event for event in events if event.get("stage") == stage and event["kind"] not in ("start", "cancelled")]
    runs = [event for event in mine if event["kind"] == "agent"]
    findings = {}
    for run in runs:
        totals = findings.setdefault(run["agent"], [0, 0])
        totals[0] += run.get("blocking", 0)
        totals[1] += run.get("non_blocking", 0)
    cells = [
        stage,
        tally(run["agent"] for run in runs) or ("none" if any(event["kind"] == "stage" for event in mine) else ""),
        ", ".join(f"{event['agent']} ({event['why']})" for event in mine if event["kind"] == "skip"),
        ", ".join(f"{agent} {blocking} / {other}" for agent, (blocking, other) in findings.items()),
        str(sum(1 for run in runs if run.get("wrong_report"))) if runs else "",
        str(sum(1 for event in mine if event["kind"] == "fix-round")) if mine else "",
        spend(runs),
    ]
    return "| " + " | ".join(cells) + " |"


def models_line(events):
    """Return the Models line: per group of agents, the model recorded for its runs."""
    parts = []
    for group, agents in MODEL_GROUPS.items():
        used = []
        for event in events:
            if event["kind"] in ("agent", "start") and event.get("agent") in agents and "model" in event:
                if event["model"] not in used:
                    used.append(event["model"])
        shown = "not recorded" if not used else used[0] if len(used) == 1 else f"mixed ({', '.join(used)})"
        parts.append(f"{group} {shown}")
    return "- Models: " + " · ".join(parts)


def task_rows(events):
    """Return the task table rows: the last 'task' event per task, with its fix rounds."""
    tasks = {}
    for event in events:
        if event["kind"] == "task":
            tasks[event["task"]] = event
    rows = []
    for name in sorted(tasks):
        event = tasks[name]
        rounds = sum(1 for other in events if other["kind"] == "fix-round" and other.get("task") == name)
        commits = ", ".join(event.get("commit", []))
        rows.append(f"| {name} | {event['path']} | {event['declared']} / {event['actual']} | {rounds} | {commits} |")
    return rows


def refusal_rows(events):
    """Return the guardrail table rows: one per policy, agent and place."""
    groups = {}
    for event in events:
        if event["kind"] == "refusal":
            groups.setdefault((event["policy"], event["agent"], event["where"]), []).append(event)
    rows = []
    for (policy, agent, where), group in groups.items():
        person = sum(1 for event in group if event.get("needed_person"))
        rounds = sum(event.get("rounds", 0) for event in group)
        rows.append(
            f"| {policy} | {len(group)} | {agent} | {where} | {rounds} | {f'yes ({person})' if person else 'no'} |"
        )
    return rows


def decisions(spec_dir):
    """Return (decision count, low-confidence decision IDs) from plan.md, or (0, []) when there is no plan."""
    path = os.path.join(spec_dir, "plan.md")
    if not os.path.exists(path):
        return 0, []
    rows = [cells for cells in table_rows(section(read_text(path), "Decisions")) if re.match(r"^D\d+$", cells[0])]
    return len(rows), [cells[0] for cells in rows if len(cells) > 4 and cells[4].lower() == "low"]


def summary(spec_dir, events, result, ci, left_open):
    """Return the text of run-summary.md."""
    heading = re.search(r"^# Spec (.+)$", read_text(os.path.join(spec_dir, "spec.md")), re.MULTILINE)
    count, low = decisions(spec_dir)
    questions = sum(event.get("count", 1) for event in events if event["kind"] == "question")
    policies = [event["policies"] for event in events if event["kind"] == "guardrails"]
    low_text = f" ({len(low)} low confidence: {', '.join(low)})" if low else " (0 low confidence)"
    lines = [
        f"# Run summary {heading.group(1) if heading else '[nnn]: [title]'}",
        "",
        f"- Result: {result} · Started {events[0]['time']} · Finished {events[-1]['time']}",
        f"- Questions asked of the user: {questions} · Decisions made: {count}{low_text}",
        "",
        "| Stage | Agents run | Agents skipped (why) | Findings per agent (blocking / non-blocking) "
        "| Wrong reports the orchestrator agent caught | Fix rounds | Spend |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *(stage_row(stage, events) for stage in STAGES),
        "",
        models_line(events),
        "",
        "| Task | Path (small / full / escalated: why) | Files declared / actual | Rounds | Commit(s) |",
        "| --- | --- | --- | --- | --- |",
        *task_rows(events),
        "",
        f"- Guardrails: {policies[-1] if policies else 'not recorded'}",
        "",
        "| Policy | Refusals | Agent | Where (pre-tool / commit / CI) | Fixed in rounds | Needed a person |",
        "| --- | --- | --- | --- | --- | --- |",
        *refusal_rows(events),
        "",
        f"- CI: {ci} · Left open (non-blocking): {left_open}",
    ]
    return "\n".join(lines) + "\n"


def unmatched(events):
    """Return a line for each stage and agent whose 'start' records differ from its 'agent' plus 'cancelled' records."""
    counts = {}
    for event in events:
        if event["kind"] in ("start", "agent", "cancelled"):
            key = (str(event.get("stage")), str(event.get("agent")))
            held = counts.setdefault(key, {"start": 0, "agent": 0, "cancelled": 0})
            held[event["kind"]] += 1
    return [f"stage {stage}, {agent}: {held['start']} start record(s), {held['agent']} agent record(s)"
            + (f", {held['cancelled']} cancelled" if held["cancelled"] else "")
            for (stage, agent), held in sorted(counts.items()) if held["start"] != held["agent"] + held["cancelled"]]


def no_agent_rows(spec_dir, events):
    """Return a line for each task, or a committed verify.md, whose stage has no agent record."""
    recorded = {event.get("task") for event in events if event["kind"] == "agent" and event.get("stage") == "build"}
    tasks = sorted({event["task"] for event in events if event["kind"] == "task"})
    if len(tasks) == 1 and None in recorded:
        recorded.add(tasks[0])
    lines = [f"stage build: task {task} is recorded but no build agent run is recorded for it"
             for task in tasks if task not in recorded]
    verified = any(event["kind"] == "agent" and event.get("agent") == "verifier-agent" for event in events)
    if os.path.exists(os.path.join(spec_dir, "verify.md")) and not verified:
        lines.append("stage verify: verify.md is committed but no verifier-agent run is recorded")
    return lines


def without_model(events):
    """Return the agent runs recorded without a model."""
    return [event for event in events if event["kind"] == "agent" and "model" not in event]


def write(args):
    """Write run-summary.md from the run log; refuse when an agent's starts and returns do not match."""
    events = load(args.spec_dir)
    if not events:
        stop(f"{log_path(args.spec_dir)} has no events")
    odd = unmatched(events)
    if odd:
        print(f"run summary: REFUSED ({len(odd)} agent(s) with a different number of start and agent records)")
        for line in odd:
            print(f"- {line}")
        print("Record 'start' before and 'agent' after every run, fix rounds and resumed agents included;")
        print("an agent you stopped before it returned gets 'cancelled' (--stage, --agent) instead.")
        return 1
    bare = no_agent_rows(args.spec_dir, events)
    if bare:
        print(f"run summary: REFUSED ({len(bare)} stage(s) ran an agent that has no row)")
        for line in bare:
            print(f"- {line}")
        print("Record 'start' and 'agent' for every agent of the stage, on the small path too, then write again.")
        return 1
    path = os.path.join(args.spec_dir, "run-summary.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(summary(args.spec_dir, events, args.result, args.ci, args.left_open))
    if without_model(events):
        print(f"run summary: {len(without_model(events))} agent run(s) have no model recorded; "
              "the Models line says 'not recorded' for them")
    print(f"run summary: wrote {path} from {len(events)} event(s)")
    return 0


def limits(spec_dir, settings):
    """Return (agent runs allowed, tokens allowed) from the project's settings file; None where it sets no limit."""
    path = settings or os.path.join(os.path.dirname(os.path.abspath(spec_dir)), "engineering-loop.md")
    found = re.search(r"Budget per run:\s*\[?(\w+)\]?\s*agent runs\s*·\s*\[?(\w+)\]?\s*tokens", read_or_empty(path))
    if not found:
        return None, None
    return tuple(int(value) if value.isdigit() else None for value in found.groups())


def read_or_empty(path):
    """Return a file's text, or nothing when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def budget(args):
    """Say whether one more agent may start: exit 1 when the agent runs used reach the limit, or the tokens do."""
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    runs = [event for event in events if event["kind"] == "agent"]
    started = sum(1 for event in events if event["kind"] == "start") - sum(
        1 for event in events if event["kind"] == "cancelled")
    used_runs = max(started, len(runs))
    used_tokens = sum(run.get("tokens", 0) for run in runs)
    unmeasured = sum(1 for run in runs if "tokens" not in run)
    max_runs, max_tokens = limits(args.spec_dir, args.settings)
    max_runs = args.runs if args.runs is not None else max_runs
    max_tokens = args.tokens if args.tokens is not None else max_tokens
    over = []
    if max_runs is not None and used_runs >= max_runs:
        over.append(f"{used_runs} agent runs, limit {max_runs}")
    if max_tokens is not None and used_tokens >= max_tokens:
        over.append(f"{used_tokens:,} tokens, limit {max_tokens:,}")
    shown = f"{used_runs} of {max_runs or 'no limit'} agent runs; {used_tokens:,} of {max_tokens or 'no limit'} tokens"
    if used_runs > len(runs):
        shown += f" ({used_runs - len(runs)} agent run(s) in flight, their tokens not yet known)"
    if unmeasured:
        shown += f" ({unmeasured} agent run(s) reported no token count)"
    if over:
        print(f"budget: REACHED ({'; '.join(over)})")
        print(f"- {shown}")
        return 1
    print(f"budget: ok ({shown})")
    return 0


def findings(args):
    """Check a saved findings file: it ends with the agent's count line and holds exactly that many labelled rows."""
    lines = [line.rstrip() for line in read_text(args.file).splitlines() if line.strip()]
    counted = COUNT_LINE.match(lines[-1]) if lines else None
    if not counted:
        print(f"findings: REFUSED ({args.file} does not end with the line 'findings: N blocking, M non-blocking')")
        return 1
    said = {"blocking": int(counted.group(1)), "non-blocking": int(counted.group(2))}
    rows = [FINDING_ROW.match(line).group(1) for line in lines[:-1] if FINDING_ROW.match(line)]
    found = {label: rows.count(label) for label in said}
    if found != said:
        print(f"findings: REFUSED ({args.file} has {found['blocking']} blocking and {found['non-blocking']} "
              f"non-blocking row(s); its last line says {said['blocking']} and {said['non-blocking']})")
        return 1
    print(f"findings: ok ({said['blocking']} blocking and {said['non-blocking']} non-blocking row(s) match the count)")
    return 0


def main(argv=None):
    """Run record, write, budget or findings; exit 0 when done, 1 when a limit or count is not met, 2 on bad input."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="append one event to .run/run-log.jsonl")
    rec.add_argument("spec_dir", help="the spec folder in the specs repo")
    rec.add_argument("kind", choices=sorted(REQUIRED),
                     help="cancelled: a started agent you stopped before it returned; stage: a stage that ran")
    rec.add_argument("--stage", choices=STAGES)
    rec.add_argument("--agent", help="agent name, for example reviewer-agent")
    rec.add_argument("--task", help="task ID, for example T01")
    rec.add_argument("--why", help="skip: why the agent was not started")
    rec.add_argument("--blocking", type=int, help="agent: blocking findings it returned")
    rec.add_argument("--non-blocking", type=int, help="agent: non-blocking findings it returned")
    rec.add_argument("--tokens", type=int, help="agent: tokens the tool reported for the run; omit if none")
    rec.add_argument("--model", help="start, agent: the model the agent was started with, or 'inherit'")
    rec.add_argument("--wrong-report", action="store_true", help="agent: your own check showed its report was wrong")
    rec.add_argument("--policy", help="refusal: the Chock policy that refused")
    rec.add_argument("--where", choices=("pre-tool", "commit", "CI"), help="refusal: where it fired")
    rec.add_argument("--rounds", type=int, help="refusal: fix rounds it took")
    rec.add_argument("--needed-person", action="store_true", help="refusal: only a person could clear it")
    rec.add_argument("--path", help="task: small, full, or 'escalated: why'")
    rec.add_argument("--declared", type=int, help="task: files in the sizing block")
    rec.add_argument("--actual", type=int, help="task: files the diff changed")
    rec.add_argument("--commit", action="append", help="task: a commit hash; repeat for more")
    rec.add_argument("--policies", help="guardrails: the armed policies, or 'none (instructions only)'")
    rec.add_argument("--count", type=int, help="question: how many were asked in the batch (default 1)")
    rec.set_defaults(run=record)
    wri = commands.add_parser("write", help="write run-summary.md from the run log")
    wri.add_argument("spec_dir", help="the spec folder in the specs repo")
    wri.add_argument("--result", default="[merged #PR | PR open #PR | stopped: reason]")
    wri.add_argument("--ci", default="[runs, failures fixed]")
    wri.add_argument("--left-open", default="[list]")
    wri.set_defaults(run=write)
    bud = commands.add_parser("budget", help="compare the run so far with its budget; exit 1 when a limit is reached")
    bud.add_argument("spec_dir", help="the spec folder in the specs repo")
    bud.add_argument("--runs", type=int, help="agent runs allowed (default: the settings file)")
    bud.add_argument("--tokens", type=int, help="tokens allowed (default: the settings file)")
    bud.add_argument("--settings", help="the settings file (default: engineering-loop.md beside the spec folder)")
    bud.set_defaults(run=budget)
    fnd = commands.add_parser("findings", help="check a saved findings file against the agent's own count line")
    fnd.add_argument("file", help="the findings file saved from an agent's reply")
    fnd.set_defaults(run=findings)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
