"""Record what happened in a run, and collect it into run-summary.md."""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import sys
import time
import unicodedata

import check_sizing
import loop_folder
import loop_paths
from loop_md import MAX_BYTES, console_replace, read, read_text, section, stdin_text, stop, table_rows, write_atomic

STAGES = ("spec", "plan", "build", "verify", "ship")
REVIEWERS = ("reviewer-agent", "security-reviewer-agent")
MODEL_GROUPS = {
    "explore": ("explorer-agent",),
    "write": ("planner-agent", "test-author-agent", "implementer-agent", "builder-agent"),
    "review": ("spec-critic-agent", "plan-reviewer-agent", "plan-challenger-agent", "reviewer-agent",
               "security-reviewer-agent", "dependency-plan-matcher-agent", "verifier-agent",
               "backlog-challenger-agent"),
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
    "fingerprint": ("task", "fingerprint"),
    "red": ("task", "test", "output"),
    "triage": ("total", "fix", "leave"),
    "finding-check": ("task", "reproduced", "security_routed", "sent_back"),
    "send-back": ("task", "sent_back", "lines"),
    "recheck": ("task", "sent_back", "withdrawn", "stood"),
    "plan-gap": ("task", "why"),
    "spec-gap": ("task", "why"),
    "overrule": ("task", "why", "lines"),
    "repair": ("line", "dropped_bytes", "dropped_sha256"),
}
PLAN_GAP_LIMIT = 3
LINE_END = re.compile(r"\r\n|\r|\n")
# a character str.splitlines breaks at but a findings file does not, then a row label: a row hidden inside another
HIDDEN_ROW = re.compile(r"[\v\f\x1c-\x1e\x85\u2028\u2029]\s*(?:[-*]\s+)?\**(?:non-)?blocking\**\s*:", re.IGNORECASE)
COUNT_LINE = re.compile(r"^`?findings: (\d+) blocking, (\d+) non-blocking`?\.?$")
FINDING_ROW = re.compile(r"^(?:[-*]\s+)?\**(blocking|non-blocking)\**\s*:\**\s*\S", re.IGNORECASE)
NONE_LINE = re.compile(r"^none:\s*\S", re.IGNORECASE)
COUNTED_LINE = re.compile(r"^counted:\s*\S", re.IGNORECASE)
# a `counted:` line in the shape "N of M refused"; any other shape (forms held, "unmeasured") names no N to enforce
REFUSED_COUNT = re.compile(r"^counted:\s*(\d+)\s+of\s+\d+\s+refused\b", re.IGNORECASE)
VERDICT_LINE = re.compile(r"^(fix before merge|leave):\s*\S", re.IGNORECASE)
WITHDRAWN_ROW = re.compile(r"^(?:[-*]\s+)?withdrawn:\s*(blocking:\s*\S.*)$", re.IGNORECASE)
EVIDENCE_MARK = " || evidence: "
REVIEW_FILE = re.compile(r"findings-review(?:-recheck)?(?:-round\d+)?\.md")
SECURITY_WORD = re.compile(r"\bsecurity\b", re.IGNORECASE)
# a blocking row's mark, [behaviour] or [other] (US spelling too), straight after its label
PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = re.compile(r"^(?:[-*]\s+)?\**blocking\**\s*:\**\s*\**\[\s*(behaviou?r|other)\s*\]\**\s*\S", re.IGNORECASE)
# False: the rule only reports (prints the open findings, exits 0). True: record task and write refuse. Switch it on
# once nothing can skip a return's marks (W3-13: end with no --findings-file); the hashes and red matching are kept.
BEHAVIOUR_REFUSES = False
ABORTED = re.compile(r"^(?:stopped|blocked)\b", re.IGNORECASE)
PLANNER_LINE = re.compile(r"^planner:\s*(?:yes|no)\s*$", re.IGNORECASE)
LABEL_WORD = re.compile(r"\bblocking\b", re.IGNORECASE)
FIELDS = (
    "stage", "agent", "task", "why", "blocking", "non_blocking", "tokens", "wrong_report", "policy", "where",
    "rounds", "needed_person", "path", "declared", "actual", "commit", "policies", "count", "model", "findings_file",
    "fingerprint", "test", "output", "total", "fix", "leave", "reproduced", "security_routed", "sent_back",
    "withdrawn", "stood", "lines", "reply", "behaviour", "behaviour_lines", "behaviour_text", "withdrawn_lines",
    "read", "code_added", "code_removed", "test_added", "test_removed", "pack_item", "line", "dropped_bytes",
    "dropped_sha256", "plan_template",
)
PACK_ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.:/-]{0,79}\Z")


def log_path(spec_dir):
    """Return the path of the run log inside the spec folder."""
    return os.path.join(spec_dir, ".run", "run-log.jsonl")


def add_event(spec_dir, kind, values):
    """Append one event of a kind to the run log, refusing it when a field the kind needs is missing."""
    missing = [name for name in REQUIRED[kind] if values.get(name) is None]
    if missing:
        stop(f"{kind} needs: {', '.join('--' + name.replace('_', '-') for name in missing)}")
    event = {"kind": kind, "time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    event.update({name: values[name] for name in FIELDS
                  if values.get(name) is not None and values[name] is not False and values[name] != []})
    os.makedirs(os.path.dirname(log_path(spec_dir)), exist_ok=True)
    with open(log_path(spec_dir), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")
    return event


def given(args):
    """Return the event fields a command line set."""
    return {name: getattr(args, name, None) for name in FIELDS}


SETUP_FAILURE = re.compile(r"ImportError|ModuleNotFoundError|SyntaxError|IndentationError|NameError|collected 0 items"
                           r"|no tests ran|Ran 0 tests|cannot find module|cannot find package|cannot find symbol"
                           r"|could not compile|compilation (?:error|failed)|\berror\[E\d+\]|\berror TS\d+"
                           r"|command not found|no such file or directory|\bENOENT\b|\bundefined: |build failed",
                           re.IGNORECASE)


FILE_EXTENSIONS = ("py", "js", "ts", "tsx", "jsx", "rs", "go", "rb", "java", "kt", "php", "cs", "c", "cc", "cpp", "mjs")


def test_name(test):
    """Return the part of --test after its last '::', ':', '.' or space, with a trailing [parameters] dropped."""
    text = re.sub(r"\[[^\]]*\]$", "", test.strip())
    return re.split(r"::|[:. ]", text)[-1]


ZERO_FAILURES = re.compile(r"\b0\s+(?:failed|failures?|errors?)\b|\b(?:failures?|errors?|failed)\s*[=:]\s*0\b"
                           r"|\bno\s+(?:failures?|errors?)\b|\bpassed\b(?!.*\b(?:failed|error))", re.IGNORECASE)
FAILURE_TOKEN = re.compile(r"\bFAILED\b|\bFAIL\b|\bFAILURE\b|AssertionError|\b[1-9]\d*\s+(?:failed|failures?|errors?)\b"
                           r"|\b(?:failures?|errors?|failed)\s*[=:]\s*[1-9]|\bERROR\b|\b\w*Error\b|\bpanic\b|Traceback"
                           r"|\bexpected\b|\bassert", re.IGNORECASE)


def real_failure(output):
    """Return whether a red line reports a failure, not a pass or a zero failure count."""
    stripped = ZERO_FAILURES.sub(" ", output)
    return bool(FAILURE_TOKEN.search(stripped))


def red_refusal(test, output):
    """Return why a red --output is refused, or '' when it is one line that shows the named test failing."""
    name = test_name(test)
    if name in FILE_EXTENSIONS:
        return f"--test {test!r} names a file, not a test: give the test's own name"
    if "\n" in output.strip() or not FAILURE_LINE.search(output) or not real_failure(output):
        return "red --output is the runner's one failing line for the test (it names an error, failure or assertion)"
    if SETUP_FAILURE.search(output):
        return "red --output shows a setup failure (import, syntax or name error, no test run), not the test failing"
    whole = re.sub(r"\[[^\]]*\]$", "", test.strip())

    def word(text):
        """Return whether the output holds the text as a whole word."""
        return re.search(rf"(?<![A-Za-z0-9_]){re.escape(text)}(?![A-Za-z0-9_])", output)

    if not name or not word(name):
        return f"red --output does not name the test {name!r} (--test after its last '::', ':', '.' or space)"
    if re.fullmatch(r"[a-z]+", name) and name != whole and not word(whole):
        return f"red --output names only {name!r}, a plain word; it must carry the whole test name {whole!r}"
    return ""


def begin_files(events):
    """Return (event, findings file its run's start named, or None) for each event; an agent record pairs with the
    earliest open start of the same stage, agent and task."""
    open_starts_, paired = {}, []
    for event in events:
        key = (event.get("stage"), event.get("agent"), event.get("task"))
        if event["kind"] == "start":
            open_starts_.setdefault(key, []).append(event.get("findings_file"))
        named = None
        if event["kind"] in ("agent", "cancelled") and open_starts_.get(key):
            named = open_starts_[key].pop(0)
        paired.append((event, named))
    return paired


def open_runs(events):
    """Return {(stage, agent): [(task, findings file or None), ...]} for the starts no return or cancel has closed.

    Keyed on stage and agent, as `write` balances them. A return that read a file closes the start that named it; any
    other return closes a start that named none; a cancel closes any start. Each prefers its own task, then the oldest.
    """
    held = {}
    for event in events:
        if event["kind"] not in ("start", "agent", "cancelled"):
            continue
        runs = held.setdefault((str(event.get("stage")), str(event.get("agent"))), [])
        task = event.get("task")
        if event["kind"] == "start":
            runs.append((task, event.get("findings_file")))
            continue
        fits = runs
        if event["kind"] == "agent":
            read = event.get("read")
            fits = [run for run in runs if run[1] == read] or [
                run for run in runs if run[1] and read and round_family(run[1]) == round_family(read)]
        closed = ([run for run in fits if run[0] == task] or fits)[:1]
        if closed:
            runs.remove(closed[0])
    return held


def unread_file_refusal(args, command):
    """Return why a return that read no findings file is refused, or '': an open start it would close named one."""
    runs = open_runs(load_or_empty(args.spec_dir)).get((str(args.stage), str(args.agent)), [])
    named = [file for task, file in runs if file and (task == args.task or not any(not f for _, f in runs))]
    if not named or any(task == args.task and not file for task, file in runs):
        return ""
    return (f"{command}: REFUSED, nothing recorded for {where(args)}; its begin named {named[0]}, so its return is "
            f"recorded only by end --findings-file with that file: the counts come from the file, never from flags")


def unread_starts(events):
    """Return a line for each open start that named a findings file no return has read."""
    return [f"stage {stage}, {agent}{' ' + task if task else ''}: begin named {file}, and no return read it"
            for (stage, agent), runs in sorted(open_runs(events).items()) for task, file in runs if file]


def pack_item_refusal(args):
    """Return why --pack-item is refused: a name that is not plain text, or a use outside a finding record."""
    items = getattr(args, "pack_item", None) or []
    if items and getattr(args, "kind", "finding-check") != "finding-check":
        return "--pack-item is only for finding-check"
    bad = [item for item in items if not PACK_ITEM.fullmatch(item)]
    return (f"--pack-item {bad[0][:40]!r} is not a check-pack item name (letters, digits, space and _.:/-, "
            "at most 80 characters)") if bad else ""


def finding_check_refusal(args):
    """Return why a finding-check is refused: a negative count, or counts not adding to the task's blocking findings."""
    refusal = pack_item_refusal(args)
    if refusal:
        return refusal
    counts = {"reproduced": args.reproduced, "security-routed": args.security_routed, "sent-back": args.sent_back}
    if any(value is not None and value < 0 for value in counts.values()):
        return "finding-check counts cannot be negative"
    if None in counts.values():
        return ""
    events = load_or_empty(args.spec_dir)
    replies = {event["reply"] for event in events if event["kind"] == "recheck" and event.get("reply")}
    ends = [event for event, begun in begin_files(events) if event["kind"] == "agent"
            and event.get("task") == args.task and event.get("agent") in REVIEWERS and "blocking" in event
            and (begun or "") not in replies]
    if not ends:
        return (f"finding-check: no reviewer return with a blocking count is recorded for {args.task}, "
                "so its counts cannot be checked")
    earlier = sum(event["reproduced"] + event.get("sent_back", 0) + event["security_routed"]
                  for event in events if event["kind"] == "finding-check" and event["task"] == args.task)
    left = sum(event["blocking"] for event in ends) - earlier
    if sum(counts.values()) != left:
        return (f"finding-check: reproduced + sent back + security routed is {sum(counts.values())}, but {args.task} "
                f"has {left} blocking finding(s) not yet tested in its recorded reviewer returns")
    return ""


COMMIT_HASH = re.compile(r"[0-9a-fA-F]{4,64}\Z")


def commit_line_counts(repo, commit):
    """Return code and test lines added and removed in one commit from git diff --numstat, or None."""
    if loop_folder.mode(repo):
        return folder_line_counts(repo, commit)
    if not COMMIT_HASH.fullmatch(commit or ""):
        return None
    code, out, _ = loop_paths.run_git(
        repo, "diff", "--no-ext-diff", "--numstat", "-z", "--no-renames", f"{commit}^", commit)
    if code != 0:
        return None
    counts = {"code_added": 0, "code_removed": 0, "test_added": 0, "test_removed": 0}
    for record_line in out.split("\0"):
        parts = record_line.split("\t", 2)
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        prefix = "test" if check_sizing.is_test(parts[2]) else "code"
        counts[prefix + "_added"] += int(parts[0])
        counts[prefix + "_removed"] += int(parts[1])
    return counts


def folder_line_counts(repo, number):
    """Return a snapshot's code and test lines added and removed against the one before it, or None."""
    if not (number or "").isdigit() or int(number) < 1:
        return None
    counts = {"code_added": 0, "code_removed": 0, "test_added": 0, "test_removed": 0}
    for added, removed, path in loop_folder.numstat(repo, str(int(number) - 1), number):
        prefix = "test" if check_sizing.is_test(path) else "code"
        counts[prefix + "_added"] += added
        counts[prefix + "_removed"] += removed
    return counts


def task_line_counts(repo, commits):
    """Return the summed line counts of a task's commits, or None when any one cannot be diffed."""
    if not commits:
        return None
    totals = {"code_added": 0, "code_removed": 0, "test_added": 0, "test_removed": 0}
    for commit in commits:
        counts = commit_line_counts(repo, commit)
        if counts is None:
            return None
        for name, value in counts.items():
            totals[name] += value
    return totals


def record(args):
    """Append one event to the run log; a red record must be one line that shows a failure."""
    if args.kind != "finding-check" and getattr(args, "pack_item", None):
        stop(pack_item_refusal(args))
    if args.kind == "finding-check":
        refusal = finding_check_refusal(args)
        if refusal:
            stop(refusal)
    if args.kind == "red" and args.output is not None and args.test is not None:
        refusal = red_refusal(args.test, args.output)
        if refusal:
            stop(refusal)
    if args.kind == "task":
        events = load_or_empty(args.spec_dir)
        if BEHAVIOUR_REFUSES and behaviour_refusal(events, args.task):
            stop(f"task: {behaviour_refusal(events, args.task)}")
        for note in behaviour_notes(events, args.task):
            print(f"task: {note}")
    if args.kind == "agent":
        refusal = unread_file_refusal(args, "record agent")
        if refusal:
            print(refusal)
            return 1
    if args.kind == "cancelled" and not open_starts(args):
        stop(f"cancelled: no open start is recorded for stage {args.stage}, {args.agent}; "
             "record 'start' (begin) before the agent is cancelled")
    values = given(args)
    if args.kind == "task":
        values.update(task_line_counts(args.repo, args.commit) or {})
    add_event(args.spec_dir, args.kind, values)
    print(f"recorded: {args.kind}")
    if args.kind == "plan-gap":
        count = sum(1 for event in load_or_empty(args.spec_dir) if event["kind"] == "plan-gap"
                    and event["task"] == args.task)
        if count >= PLAN_GAP_LIMIT:
            print(f"third PLAN GAP: the task fails ({args.task} has {count} PLAN GAPs recorded); "
                  "mark it failed and its dependents blocked")
            return 1
        print(f"plan-gap: {count} of {PLAN_GAP_LIMIT - 1} allowed for {args.task}")
    if args.kind == "spec-gap" and sum(1 for event in load_or_empty(args.spec_dir) if event["kind"] == "spec-gap") > 1:
        print(f"second SPEC GAP in this run: {args.task} fails, with the finding as the reason")
        return 1
    return 0


def open_starts(args):
    """Return how many starts of the stage and agent have neither an agent return nor a cancelled record."""
    held = 0
    for event in load_or_empty(args.spec_dir):
        if event.get("stage") == args.stage and event.get("agent") == args.agent:
            held += {"start": 1, "agent": -1, "cancelled": -1}.get(event["kind"], 0)
    return held


def parse_event(line):
    """Return the event a run-log line holds, or None when the line is not one."""
    try:
        event = json.loads(line)
        event["kind"]
    except (ValueError, KeyError, TypeError):
        return None
    return event


def load(spec_dir):
    """Return the events in the run log, or stop when a line is not an event."""
    try:
        lines = read_text(log_path(spec_dir)).splitlines()
    except UnicodeDecodeError:
        stop(f"{log_path(spec_dir)} is not valid UTF-8; a cut last line is dropped by 'repair'")
    events = []
    last = max((number for number, line in enumerate(lines, 1) if line.strip()), default=0)
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        event = parse_event(line)
        if event is None:
            hint = "; a cut last line is dropped by 'repair'" if number == last else ""
            stop(f"{log_path(spec_dir)} line {number} is not an event written by 'record'{hint}")
        events.append(event)
    return events


def repair(args):
    """Drop a cut last line of the run log and say so; any other bad line is left for a person."""
    path = log_path(args.spec_dir)
    if not os.path.exists(path):
        print(f"repair: no run log at {path}; nothing to repair")
        return 0
    with open(path, "rb") as handle:
        data = handle.read()
    raw = data.split(b"\n")
    if raw and raw[-1] == b"":
        raw.pop()

    def event_of(line):
        try:
            return parse_event(line.decode("utf-8"))
        except UnicodeDecodeError:
            return None

    full = [(number, line) for number, line in enumerate(raw, 1) if line.strip()]
    bad = [number for number, line in full if event_of(line) is None]
    last = full[-1][0] if full else 0
    if bad and bad != [last]:
        print(f"repair: REFUSED, line {bad[0]} of {path} is not an event and is not the last line; only a cut last "
              "line is dropped. Nothing changed; a person edits the file")
        return 1
    kept = [line.rstrip(b"\r") for number, line in full if number not in bad]
    text = b"".join(line + b"\n" for line in kept)
    if not bad and data == text:
        print("repair: the run log is whole; nothing to repair")
        return 0
    write_atomic(path, text.decode("utf-8"))
    if not bad:
        print(f"repair: the last line of {path} had no line end; added it; kept {len(kept)} event(s)")
        return 0
    dropped = raw[bad[0] - 1]
    add_event(args.spec_dir, "repair", {"line": bad[0], "dropped_bytes": len(dropped),
                                        "dropped_sha256": hashlib.sha256(dropped).hexdigest()})
    print(f"repair: dropped line {bad[0]} of {path} ({len(dropped)} bytes, not an event: a write cut short); "
          f"kept {len(kept)} event(s) and recorded the drop in the log")
    return 0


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
        ", ".join(f"{event['agent']} ({event['why']})" for event in mine
                  if event["kind"] == "skip" and event["agent"] not in findings),  # an agent that ran is not skipped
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


def line_cell(event, prefix):
    """Return added / removed for one kind of file, or unmeasured when the diff could not be read."""
    added, removed = event.get(prefix + "_added"), event.get(prefix + "_removed")
    return f"{added} / {removed}" if added is not None and removed is not None else "unmeasured"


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
        rows.append(
            f"| {name} | {event['path']} | {event['declared']} / {event['actual']} | {line_cell(event, 'code')} | "
            f"{line_cell(event, 'test')} | {rounds} | {commits} |"
        )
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


def non_blocking_line(events):
    """Return the non-blocking line: how many were returned and the branch review's verdict on each."""
    returned = sum(event.get("non_blocking", 0) for event in events if event["kind"] == "agent")
    verdicts = [event for event in events if event["kind"] == "triage"]
    if not verdicts:
        return f"Non-blocking findings: {returned} returned · branch review verdicts: none recorded"
    last = verdicts[-1]
    return (f"Non-blocking findings: {returned} returned · branch review verdicts on {last['total']}: "
            f"{last['fix']} fix before merge, {last['leave']} leave")


def plan_gap_line(events):
    """Return the PLAN GAP line: how many were recorded for each task."""
    gaps = tally(event["task"] for event in events if event["kind"] == "plan-gap")
    return f"PLAN GAPs: {gaps}" if gaps else "PLAN GAPs: none recorded"


def blocking_check_line(events):
    """Return the blocking-findings line: how many were reproduced, sent back, withdrawn by their reviewer, or stood."""
    checks = [event for event in events if event["kind"] == "finding-check"]
    rechecks = [event for event in events if event["kind"] == "recheck"]
    sent = sum(event["sent_back"] for event in events if event["kind"] == "send-back")
    if not checks and not rechecks and not sent:
        return "Blocking findings tested: none recorded"
    return (f"Blocking findings tested: {sum(event['reproduced'] for event in checks)} reproduced, "
            f"{sum(event['security_routed'] for event in checks)} security routed without reproduction, "
            f"{sent} sent back to their reviewer once, "
            f"{sum(event['withdrawn'] for event in rechecks)} withdrawn by their reviewer, "
            f"{sum(event['stood'] for event in rechecks)} stood with evidence")


def feature_name(spec_dir):
    """Return the feature a layout-2 spec folder is (its folder's name, the id the run is by), else None."""
    spec = os.path.abspath(spec_dir)
    inside = os.path.isfile(os.path.join(os.path.dirname(spec), loop_paths.SPLIT_FILE))
    return os.path.basename(spec) if inside else None


LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_CEILING_DIRECTORIES")


@contextlib.contextmanager
def own_repo_only():
    """Run the body with the caller's git location variables removed, so git finds the folder's own repo."""
    held = {name: os.environ.pop(name) for name in LOCATION if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(held)


def tool_version(plugin_dir):
    """Return the version in the plugin's plugin.json, or 'unmeasured' when it cannot be read or is not a version."""
    manifest = os.path.join(plugin_dir, ".claude-plugin", "plugin.json")
    try:
        if not os.path.isfile(manifest) or os.path.getsize(manifest) > MAX_BYTES:
            return "unmeasured"
        found = json.loads(read_text(manifest)).get("version")
    except (SystemExit, OSError, ValueError, AttributeError, RecursionError):
        return "unmeasured"
    if isinstance(found, str) and re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,63}", found):
        return found
    return "unmeasured"


def git_text(plugin_dir, *args):
    """Return the text of a git read in the plugin folder, or None when git fails or the call stops."""
    try:
        done = read(plugin_dir, *args)
    except SystemExit:
        return None
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else None


def tool_commit(plugin_dir):
    """Return the plugin's own commit (with ' (modified)' when its folder differs), else 'unmeasured'.

    Only when git's top folder is the plugin folder or the folder that holds it as plugins/engineering-loop, and
    plugin.json is tracked at HEAD there; a plugin inside another repository or a gitfile to one gives 'unmeasured'.
    """
    root = os.path.realpath(plugin_dir)
    with own_repo_only():
        top = git_text(root, "rev-parse", "--show-toplevel") if os.path.isdir(root) else None
        if not top:
            return "unmeasured"
        top = os.path.realpath(top)
        if root not in (top, os.path.realpath(os.path.join(top, "plugins", "engineering-loop"))):
            return "unmeasured"
        rel = os.path.relpath(os.path.join(root, ".claude-plugin", "plugin.json"), top).replace(os.sep, "/")
        head = git_text(root, "rev-parse", "HEAD")
        if (git_text(top, "ls-tree", "--name-only", "HEAD", "--", rel) != rel
                or not head or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head)):
            return "unmeasured"
        changed = git_text(root, "status", "--porcelain", "--untracked-files=all", "--", ".")
    return "unmeasured" if changed is None else head + (" (modified)" if changed else "")


def tool_line(plugin_dir):
    """Return the Tool line: the plugin.json version and the git commit of the plugin folder, else 'unmeasured'."""
    return f"- Tool: engineering-loop version {tool_version(plugin_dir)} · commit {tool_commit(plugin_dir)}"


def summary(spec_dir, events, result, ci, left_open, plugin_dir=PLUGIN_DIR):
    """Return the text of run-summary.md."""
    heading = re.search(r"^# Spec (.+)$", read_text(os.path.join(spec_dir, "spec.md")), re.MULTILINE)
    count, low = decisions(spec_dir)
    questions = sum(event.get("count", 1) for event in events if event["kind"] == "question")
    policies = [event["policies"] for event in events if event["kind"] == "guardrails"]
    low_text = f" ({len(low)} low confidence: {', '.join(low)})" if low else " (0 low confidence)"
    lines = [
        f"# Run summary {heading.group(1) if heading else feature_name(spec_dir) or '[feature]: [title]'}",
        "",
        f"- Result: {result} · Started {events[0]['time']} · Finished {events[-1]['time']}",
        tool_line(plugin_dir),
        f"- Questions asked of the user: {questions} · Decisions made: {count}{low_text}",
        "",
        "| Stage | Agents run | Agents skipped (why) | Findings per agent (blocking / non-blocking) "
        "| Wrong reports the orchestrator agent caught | Fix rounds | Spend |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *(stage_row(stage, events) for stage in STAGES),
        "",
        models_line(events),
        "",
        ("| Task | Path (small / full / escalated: why) | Files declared / actual | Code lines added / removed "
         "| Test lines added / removed | Rounds | Commit(s) |"),
        "| --- | --- | --- | --- | --- | --- | --- |",
        *task_rows(events),
        "",
        f"- Guardrails: {policies[-1] if policies else 'not recorded'}",
        "",
        "| Policy | Refusals | Agent | Where (pre-tool / commit / CI) | Fixed in rounds | Needed a person |",
        "| --- | --- | --- | --- | --- | --- |",
        *refusal_rows(events),
        "",
        f"- {non_blocking_line(events)}",
        f"- {blocking_check_line(events)}",
        f"- {plan_gap_line(events)}",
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
    unread = unread_starts(events)
    if unread:
        print(f"run summary: REFUSED ({len(unread)} findings file(s) named at begin and never read at end)")
        for line in unread:
            print(f"- {line}")
        print("End each such run with end --findings-file and the file its begin named, or record it 'cancelled'.")
        return 1
    bare = no_agent_rows(args.spec_dir, events)
    if bare:
        print(f"run summary: REFUSED ({len(bare)} stage(s) ran an agent that has no row)")
        for line in bare:
            print(f"- {line}")
        print("Record 'start' and 'agent' for every agent of the stage, on the small path too, then write again.")
        return 1
    tasks = sorted({event["task"] for event in events if event["kind"] == "agent" and event.get("task")
                    and "behaviour" in event})
    notes = [note for task in tasks for note in behaviour_notes(events, task)]
    if notes and BEHAVIOUR_REFUSES and not ABORTED.match(args.result):
        print(f"run summary: REFUSED ({len(notes)} behaviour finding(s) with no red test after the return)")
    for note in notes:
        print(f"- {note}")
    if notes and BEHAVIOUR_REFUSES and not ABORTED.match(args.result):
        return 1
    path = os.path.join(args.spec_dir, "run-summary.md")
    write_atomic(path, summary(args.spec_dir, events, args.result, args.ci, args.left_open,
                                           args.plugin_dir))
    if without_model(events):
        print(f"run summary: {len(without_model(events))} agent run(s) have no model recorded; "
              "the Models line says 'not recorded' for them")
    print(f"run summary: wrote {path} from {len(events)} event(s)")
    return 0


def limit_value(text, what, path):
    """Return a budget number, None for 'none', or stop when the value is neither."""
    word = text.strip().lower()
    if word == "none":
        return None
    digits = word.replace(",", "").replace("_", "")
    if not (digits.isascii() and digits.isdigit()):
        stop(f"{path}: 'Budget per run' {what} is '{text.strip()}': write a whole number or none")
    return int(digits)


def limits(spec_dir, settings):
    """Return (agent runs allowed, tokens allowed) from the project's settings file; None where it sets no limit."""
    path = settings or os.path.join(os.path.dirname(os.path.abspath(spec_dir)), "engineering-loop.md")
    line = re.search(r"Budget per run:(.*)", read_or_empty(path))
    if not line:
        stop(f"{path} is missing or has no 'Budget per run:' line, so the run has no limit to check: "
             "add `Budget per run: N agent runs · none tokens` to the settings file (a person's change)")
    found = re.search(r"\[?([^\[\]·]+?)\]?\s*agent runs\s*·\s*\[?([^\[\]·]+?)\]?\s*tokens", line.group(1))
    if not found:
        stop(f"{path}: 'Budget per run' must read: [N] agent runs · [N] tokens, with a whole number or none")
    return limit_value(found.group(1), "agent runs", path), limit_value(found.group(2), "tokens", path)


def read_or_empty(path):
    """Return a file's text, or nothing when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def lowest(flag, limit):
    """Return the settings file's limit, lowered (never raised) by a command-line limit."""
    if flag is None:
        return limit
    return flag if limit is None else min(flag, limit)


def whole(text):
    """Argparse type: a whole number, zero or more."""
    if not (text.isascii() and text.isdigit()):
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number of zero or more")
    return int(text)


def budget_state(spec_dir, runs, tokens, settings):
    """Return (what is over its limit, the usage line) for the run so far."""
    events = load(spec_dir) if os.path.exists(log_path(spec_dir)) else []
    done = [event for event in events if event["kind"] == "agent"]
    started = sum(1 for event in events if event["kind"] == "start") - sum(
        1 for event in events if event["kind"] == "cancelled")
    used_runs = max(started, len(done))
    used_tokens = sum(run.get("tokens", 0) for run in done)
    unmeasured = sum(1 for run in done if "tokens" not in run)
    max_runs, max_tokens = limits(spec_dir, settings)
    max_runs = lowest(runs, max_runs)
    max_tokens = lowest(tokens, max_tokens)
    over = []
    if max_runs is not None and used_runs >= max_runs:
        over.append(f"{used_runs} agent runs, limit {max_runs}")
    if max_tokens is not None and used_tokens >= max_tokens:
        over.append(f"{used_tokens:,} tokens, limit {max_tokens:,}")
    if max_tokens is not None and unmeasured:
        over.append(f"token budget cannot be checked: {unmeasured} run(s) reported no usage: "
                    "this host reported no usage: set the token budget to none in the settings file "
                    "(a person's change), or record each agent's tokens")
    token_limit = f"{max_tokens:,}" if max_tokens else "no limit"
    shown = f"{used_runs} of {max_runs or 'no limit'} agent runs; {used_tokens:,} of {token_limit} tokens"
    if used_runs > len(done):
        shown += f" ({used_runs - len(done)} agent run(s) in flight, their tokens not yet known)"
    if unmeasured:
        shown += f" ({unmeasured} agent run(s) reported no token count)"
    return over, shown


def budget(args):
    """Say whether one more agent may start: exit 1 when the agent runs used reach the limit, or the tokens do."""
    over, shown = budget_state(args.spec_dir, args.runs, args.tokens, args.settings)
    if over:
        print(f"budget: REACHED ({'; '.join(over)})")
        print(f"- {shown}")
        return 1
    print(f"budget: ok ({shown})")
    return 0


FAILURE_LINE = re.compile(r"error|fail|assert|exception|traceback|panic|expected", re.IGNORECASE)
VOLATILE = (
    (re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?"), "<time>"),
    (re.compile(r"\b\d+(?:\.\d+)?\s*(?:ms|s|sec|seconds|m)\b"), "<duration>"),
    (re.compile(r"(?:/tmp|/var/folders|/private/tmp)/[^\s:'\"]+"), "<tmp>"),
    (re.compile(r"0x[0-9a-fA-F]+"), "<addr>"),
    (re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b"), "<hash>"),
)


def fingerprint_of(text):
    """Return a sha256 of the failing lines of check output, with times, durations, temp paths and hashes removed."""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        for pattern, token in VOLATILE:
            line = pattern.sub(token, line)
        if line:
            lines.append(line)
    failing = [line for line in lines if FAILURE_LINE.search(line)] or lines
    return hashlib.sha256("\n".join(failing).encode("utf-8")).hexdigest()[:16]


def red_runs(args):
    """Print the red runs recorded in build, one line per locked test; exit 1 when there are none."""
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    reds = [event for event in events if event["kind"] == "red"]
    for event in reds:
        print(f"{event['task']} | {event['test']} | {event['output']}")
    if not reds:
        print("red runs: none recorded; break each requirement's test yourself")
    return 0 if reds else 1


def fingerprint(args):
    """Record a task's failure fingerprint; exit 1 when the same failure came twice running."""
    text = read_text(args.file) if args.file else stdin_text()
    if not text.strip():
        stop("fingerprint needs the failing check output, from --file or stdin")
    value = fingerprint_of(text)
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    earlier = [event["fingerprint"] for event in events
               if event["kind"] == "fingerprint" and event.get("task") == args.task]
    add_event(args.spec_dir, "fingerprint", {"task": args.task, "fingerprint": value})
    if earlier and earlier[-1] == value:
        print(f"fingerprint: REPEATED {value} for {args.task}: the same failure as the last round; "
              "start no further fix round")
        return 1
    print(f"fingerprint: {value} recorded for {args.task} ({'changed' if earlier else 'first'})")
    return 0


def where(args):
    """Return 'stage agent task' for the agent a command line names."""
    return " ".join(part for part in (args.stage, args.agent, args.task) if part)


@contextlib.contextmanager
def budget_lock(spec_dir, name="budget.lock"):
    """Hold a lock of the run, so two parallel callers cannot both take the last slot or lose each other's write."""
    path = os.path.join(os.path.dirname(log_path(spec_dir)), name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    last = None
    for _ in range(1200):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except OSError as error:
            if not loop_paths.lock_busy(error):
                raise
            last = error
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(path) > 120:
                    os.remove(path)
            time.sleep(0.05)
    else:
        stop("begin: " + loop_paths.lock_message(path, last, f"another begin holds {path}; remove it if no run is "
                                                              "starting an agent"))
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


PLAN_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "rules", "templates",
                             "plan.md")
TEMPLATE_MARK = re.compile(r"^<!-- template: ([\w-]+) -->[ \t]*$", re.MULTILINE)


def plan_template_version():
    """Return the version name the plan template carries in its marker line, or None when it carries none."""
    try:
        found = TEMPLATE_MARK.search(read_text(PLAN_TEMPLATE))
    except OSError:
        return None
    return found.group(1) if found else None


def agent_name_refusal(name):
    """Return why begin refuses an agent name, or '' for a name the plugin ships (MODEL_GROUPS names them all)."""
    known = sorted(agent for agents in MODEL_GROUPS.values() for agent in agents)
    if name in known:
        return ""
    return f"begin: unknown agent name {name!r}; accepted: {', '.join(known)}"


def begin(args):
    """Check the budget and, only when there is room, record the start of one agent run: one call, one line."""
    refusal = agent_name_refusal(args.agent)
    if refusal:
        stop(refusal)
    with budget_lock(args.spec_dir):
        return begin_locked(args)


def begin_locked(args):
    """Do begin's budget check and start record; the caller holds the budget lock."""
    over, shown = budget_state(args.spec_dir, args.runs, args.tokens, args.settings)
    if over:
        print(f"begin: REFUSED, budget REACHED ({'; '.join(over)}); start no agent and record no start")
        print(f"- {shown}")
        return 1
    values = given(args)
    values["tokens"] = None
    if args.stage == "plan":
        values["plan_template"] = plan_template_version()  # the plan reviewer agent refuses a plan that lost this marker
    if args.findings_file:
        target = findings_target(args.spec_dir, args.findings_file)
        if os.path.exists(target):
            stop(f"begin: {args.findings_file} exists; an earlier round's file is never overwritten "
                 "(name this one -round2, -round3)")
        values["findings_file"] = findings_rel(args.spec_dir, target)
        for (stage, agent), runs in open_runs(load_or_empty(args.spec_dir)).items():
            for task, file in runs:
                if file == values["findings_file"]:
                    given_as = f"{args.findings_file} (recorded as {file})" if args.findings_file != file else file
                    cancel = f"collect_run_summary.py record {args.spec_dir} cancelled --stage {stage} --agent {agent}"
                    stop(f"begin: {given_as} is already named by an open start of {stage} {agent}"
                         f"{' ' + task if task else ''}; if that agent never returned, run: "
                         f"{cancel}{' --task ' + task if task else ''}")
    add_event(args.spec_dir, "start", values)
    print(f"begin: {where(args)} recorded; budget ok ({shown})")
    return 0


def finish(args, counts, file=None, read=None):
    """Record the return of one agent run, with its findings counts and the file read when it has them; return the
    line to print."""
    values = given(args)
    values["findings_file"], values["read"] = None, read
    if counts:
        values["blocking"], values["non_blocking"] = counts
    marked = behaviour_rows(read_text(file)) if counts and file and args.agent in REVIEWERS else []
    if marked:
        values["behaviour"], values["behaviour_lines"] = len(marked), [digest(row) for row in marked]
        values["behaviour_text"] = marked
    add_event(args.spec_dir, "agent", values)
    line = f"{where(args)} recorded"
    if counts:
        line += f" (findings: {counts[0]} blocking, {counts[1]} non-blocking)"
        line += f"; read {file}" if counts[0] and file else "; nothing blocking, the file need not be read"
    if marked:
        line += f"; {len(marked)} behaviour finding(s): each needs a new test recorded red before {args.task} closes"
    return line


def amend(args):
    """Mark the latest recorded return of a stage, agent and task as a wrong report, after your own check showed it."""
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    mine = [event for event in events if event["kind"] == "agent" and all(
        event.get(name) == getattr(args, name) for name in ("stage", "agent", "task"))]
    if not mine:
        print(f"end: REFUSED, no recorded return of {where(args)} to amend")
        return 1
    rows = mine[-1].get("behaviour_text") or []
    if (args.agent == "security-reviewer-agent" and mine[-1].get("behaviour")) \
            or any(SECURITY_WORD.search(row) for row in rows):
        print(f"end: REFUSED, nothing amended ({where(args)} carries a behaviour finding; a security finding is never "
              "closed by amend; amend closes a general reviewer's wrong report only)")
        return 1
    mine[-1]["wrong_report"] = True
    write_atomic(log_path(args.spec_dir), "".join(json.dumps(event, sort_keys=True) + "\n" for event in events))
    print(f"end: {where(args)}: its latest return is now a wrong report")
    return 0


def end(args):
    """Record the return of one agent run; with its findings file, check the count first and refuse a mismatch."""
    if args.amend:
        if not args.wrong_report:
            stop("--amend needs --wrong-report")
        return amend(args)
    counts, given_file = None, None
    if not args.findings_file:
        refusal = unread_file_refusal(args, "end")
        if refusal:
            print(refusal)
            return 1
    if args.findings_file:
        given_file = findings_rel(args.spec_dir, findings_target(args.spec_dir, args.findings_file))
        runs = open_runs(load_or_empty(args.spec_dir)).get((str(args.stage), str(args.agent)), [])
        named = [file for task, file in runs if task == args.task]
        if given_file not in named and not recovers(args.spec_dir, given_file, named, "end"):
            stop(f"end: --findings-file {args.findings_file} is not the file begin named for {where(args)}")
        if args.blocking is not None or args.non_blocking is not None:
            stop("end takes --findings-file or --blocking and --non-blocking, not both")
        file_text = read_text(args.findings_file)
        counts, message = check_findings(file_text, args.findings_file)
        if counts is not None:
            message = evidence_refusal(file_text, os.path.join(args.spec_dir, given_file))
            counts = None if message else counts
        if counts is None:
            print(message)
            again = "save the reply again, in full"
            follows = recovery(args.spec_dir, given_file)
            if follows and follows[0] == "save":
                again = f"save the reply in full as {follows[1]}, which end takes"
            elif follows:
                again = f"end takes {follows[1]}, the round saved whole after it"
            print(f"end: REFUSED, nothing recorded for {where(args)}; {again}, then end again")
            return 1
    print(f"end: {finish(args, counts, args.findings_file, given_file)}")
    return 0


def findings_target(spec_dir, file):
    """Return a findings file's real path, or stop when it is not findings-*.md under the spec folder's .run/handoff."""
    base = os.path.realpath(os.path.join(spec_dir, ".run", "handoff"))
    target = os.path.realpath(file)
    inside = target.startswith(base + os.sep)
    if not inside or not re.fullmatch(r"findings-[\w.-]*\.md", os.path.basename(target)):
        stop(f"save-findings writes only findings-*.md under {base}, not {file}")
    return target


def findings_rel(spec_dir, target):
    """Return a findings file's path relative to the spec folder, as a start event records it."""
    return os.path.relpath(target, os.path.realpath(spec_dir)).replace(os.sep, "/")


def round_family(rel):
    """Return a findings file's path without its -roundN suffix: the name every round of one file shares."""
    return re.sub(r"-round\d+(?=\.md$)", "", rel)


def round_number(rel):
    """Return the round a findings file's name stands for: 1 without a -roundN suffix."""
    found = re.search(r"-round([1-9]\d*)\.md$", rel)
    return int(found.group(1)) if found else 1


def round_name(rel, number):
    """Return the name of round number of the findings file rel is a round of."""
    family = round_family(rel)
    return family if number == 1 else f"{family[:-len('.md')]}-round{number}.md"


def cut_file(spec_dir, rel):
    """Say whether the findings file exists and fails its own check: a reply whose save was cut short."""
    path = os.path.join(spec_dir, rel)
    if not os.path.isfile(path):
        return False
    try:
        return check_findings(read_text(path), path)[0] is None
    except UnicodeDecodeError:
        return True


def rounds_from(spec_dir, named):
    """Return the findings file named and the rounds that follow it one by one, as far as each exists."""
    if not os.path.isfile(os.path.join(spec_dir, named)):
        return []
    chain, number = [named], round_number(named) + 1
    while os.path.isfile(os.path.join(spec_dir, round_name(named, number))):
        chain.append(round_name(named, number))
        number += 1
    return chain


def recovery(spec_dir, named):
    """Return what follows a begin-named findings file whose save was cut short: ('end', the one file end takes) once
    a later round saved whole, ('save', the one name save-findings takes) while every round so far is cut, else None.
    The file end takes is the first round that passes its check, and no other."""
    chain = rounds_from(spec_dir, named)
    if not chain or chain[0] != named or not cut_file(spec_dir, named):
        return None
    for rel in chain:
        if not cut_file(spec_dir, rel):
            return ("end", rel)
    return ("save", round_name(named, round_number(chain[-1]) + 1))


def recovers(spec_dir, rel, named, what):
    """Say whether rel is the file a cut begin-named file leaves for what ('end' or 'save') among the named ones."""
    return any(recovery(spec_dir, name) == (what, rel) for name in named)


def given_paths(spec_dir):
    """Return the findings files the orchestrator named in `begin --findings-file`, relative to the spec folder."""
    events = load(spec_dir) if os.path.exists(log_path(spec_dir)) else []
    return {event["findings_file"] for event in events if event["kind"] == "start" and event.get("findings_file")}


def save_findings(args):
    """Save a stdin reply as the findings file the orchestrator named at `begin`; record nothing."""
    target = findings_target(args.spec_dir, args.file)
    text = stdin_text().rstrip() + "\n"
    rel, named = findings_rel(args.spec_dir, target), given_paths(args.spec_dir)
    if rel not in named and not recovers(args.spec_dir, rel, named, "save"):
        print(f"save-findings: REFUSED, nothing written; {args.file} is not a path the orchestrator gave "
              "(begin --findings-file); write only the exact file you were given")
        return 1
    counts, message = check_findings(text, args.file)
    if counts is None:
        print(message)
        print("save-findings: REFUSED, nothing written; correct the line it names or the count line, then run it again")
        return 1
    message = evidence_refusal(text, target)
    if message:
        print(message)
        print("save-findings: REFUSED, nothing written; answer the item it names, then run it again")
        return 1
    os.makedirs(os.path.dirname(target), exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        follows = recovery(args.spec_dir, rel)
        if follows and follows[0] == "save":
            print(f"save-findings: REFUSED ({args.file} exists and is cut short; it is never overwritten. Save the "
                  f"reply as {follows[1]} in the same folder: save-findings and end take it)")
            return 1
        if follows:
            print(f"save-findings: REFUSED ({args.file} exists and is cut short; {follows[1]} was saved whole after "
                  "it, and end takes that file)")
            return 1
        print(f"save-findings: REFUSED ({args.file} exists; an earlier round's file is never overwritten, "
              "name this one -round2, -round3)")
        return 1
    print(f"save-findings: saved {args.file}: findings: {counts[0]} blocking, {counts[1]} non-blocking")
    return 0


def file_lines(text):
    """Return a findings file's lines, split at line ends only; U+2028 and U+2029 stay inside their row."""
    return LINE_END.split(text)


def check_findings(text, name):
    """Return ((blocking, non-blocking), message) when the text is finding rows then its count line, and they match."""
    numbered = [(number, line.rstrip()) for number, line in enumerate(file_lines(text), 1) if line.strip()]
    counted = COUNT_LINE.match(numbered[-1][1]) if numbered else None
    if not counted:
        return None, f"findings: REFUSED ({name} does not end with the line 'findings: N blocking, M non-blocking')"
    said = {"blocking": int(counted.group(1)), "non-blocking": int(counted.group(2))}
    rows = []
    for number, line in numbered[:-1]:
        if HIDDEN_ROW.search(line):
            return None, (f"findings: REFUSED ({name} line {number} has a 'blocking:' or 'non-blocking:' label after "
                          f"a line or paragraph separator inside it; each finding goes on its own line: "
                          f"{line[:80]!r})")
        row = FINDING_ROW.match(line)
        if row:
            rows.append(row.group(1).lower())
        elif (NONE_LINE.match(line) or COUNTED_LINE.match(line)) and LABEL_WORD.search(line):
            return None, (f"findings: REFUSED ({name} line {number} is a 'none:' or 'counted:' line with the word "
                          f"'blocking' in it; a finding goes on its own 'blocking:' or 'non-blocking:' row: "
                          f"{line[:80]!r})")
        elif WITHDRAWN_ROW.match(line):
            if "security" in os.path.basename(name).lower() or SECURITY_WORD.search(line):
                return None, (f"findings: REFUSED ({name} line {number} withdraws a security finding; a security "
                              f"finding is never withdrawn through this path: {line[:80]!r})")
        elif not (NONE_LINE.match(line) or COUNTED_LINE.match(line) or PLANNER_LINE.match(line)):
            return None, (f"findings: REFUSED ({name} line {number} is not a finding row ('blocking:' or "
                          f"'non-blocking:' first), a 'none:' line, a 'counted:' line or a 'planner:' line: "
                          f"{line[:80]!r})")
    if rows and any(NONE_LINE.match(line) for _, line in numbered[:-1]):
        return None, f"findings: REFUSED ({name} has finding rows and a 'none:' line; 'none:' is for no findings)"
    found = {label: rows.count(label) for label in said}
    if found != said:
        return None, (f"findings: REFUSED ({name} has {found['blocking']} blocking and {found['non-blocking']} "
                      f"non-blocking row(s); its last line says {said['blocking']} and {said['non-blocking']})")
    refused = [line for _, line in numbered[:-1] if (m := REFUSED_COUNT.match(line)) and int(m.group(1)) > 0]
    if refused and not any((m := MARK.match(line)) and m.group(1).lower().startswith("behavi")
                           for _, line in numbered[:-1]):
        return None, (f"findings: REFUSED ({name} counts refused inputs above 0 ({refused[0][:60]!r}) and has no "
                      f"blocking [behaviour] row naming one; a control that fires on a correct change has failed)")
    return (said["blocking"], said["non-blocking"]), (
        f"findings: ok ({said['blocking']} blocking and {said['non-blocking']} non-blocking row(s) match the count)")


EVIDENCE_FILE = re.compile(r"findings-evidence(?:-round(\d+))?\.md$")
REPEATED = "\0repeated"
EVIDENCE_ANSWER = re.compile(r"\bevidence (\d+):\s*(fix\b|keep:(.*))", re.IGNORECASE)


def evidence_answers(text):
    """Return {item number: reason text or None for fix} for the evidence rows of a findings text."""
    found = {}
    for line in file_lines(text):
        answer = EVIDENCE_ANSWER.search(line)
        if answer:
            number = int(answer.group(1))
            if number in found:
                found[number] = REPEATED
            else:
                found[number] = None if answer.group(3) is None else answer.group(3).strip()
    return found


def evidence_refusal(text, path):
    """Return a refusal when an evidence item has no answer, or a `keep:` with no reason; else an empty string."""
    named = EVIDENCE_FILE.search(os.path.basename(path))
    listing = os.path.join(os.path.dirname(path), "yagni-evidence.md")
    if not named or not os.path.isfile(listing):
        return ""
    items = {int(number) for number in re.findall(r"^(\d+)\. ", read_text(listing), re.MULTILINE)}
    if not items:
        return ""
    answers = evidence_answers(text)
    for number in range(1, int(named.group(1) or 1)):
        earlier = os.path.join(os.path.dirname(path), "findings-evidence" + (f"-round{number}" if number > 1 else "")
                               + ".md")
        if os.path.isfile(earlier):
            answers = {**evidence_answers(read_text(earlier)), **answers}
    name = os.path.basename(path)
    for number in sorted(answers):
        if number not in items:
            return f"findings: REFUSED ({name} answers evidence {number}, which is not an item of yagni-evidence.md)"
    for number in sorted(items):
        if number not in answers:
            return f"findings: REFUSED ({name} has no answer for evidence {number}; answer `fix` or `keep: <reason>`)"
        if answers[number] == REPEATED:
            return f"findings: REFUSED ({name} answers evidence {number} twice; one row per item)"
        if answers[number] is not None and not re.search(r"[^\W_]", answers[number]):
            return f"findings: REFUSED ({name} answers evidence {number} with `keep:` and no reason)"
    return ""


def findings(args):
    """Check a saved findings file: it ends with the agent's count line and holds exactly that many labelled rows."""
    text = read_text(args.file)
    counts, message = check_findings(text, args.file)
    if counts:
        message = evidence_refusal(text, args.file) or message
        counts = None if message.startswith("findings: REFUSED") else counts
    print(message)
    return 0 if counts else 1


def blocking_lines(text):
    """Return the 'blocking:' rows of a findings file, whole, in order."""
    rows = [(FINDING_ROW.match(line.strip()), line.strip()) for line in file_lines(text)]
    return [line for row, line in rows if row and row.group(1).lower() == "blocking" or HIDDEN_ROW.search(line)]


def mark_of(line):
    """Return 'behaviour' or 'other' from a blocking row's mark, or '' when the row has none."""
    found = MARK.match(line)
    return "other" if found and found.group(1).lower() == "other" else "behaviour" if found else ""


def behaviour_rows(text):
    """Return the blocking rows of a findings file that carry the mark [behaviour], whole, in order."""
    return [line for line in blocking_lines(text) if mark_of(line) == "behaviour"]


def digest(line):
    """Return the hash a send-back, recheck or overrule record keeps for a finding row."""
    return hashlib.sha1(line.encode()).hexdigest()


def open_behaviour(events, task):
    """Return (agent, row) for each behaviour finding of a task that is open. A row is judged at the first return that
    carried it: it is closed by a red record of the task after that return, a withdrawal by its reviewer, an overrule,
    or because that return was amended as a wrong report; a later clean return of the reviewer releases nothing."""
    replies = {event["reply"] for event in events if event["kind"] == "recheck" and event.get("reply")}
    gone = {line for event in events if event.get("task") == task and event["kind"] in ("recheck", "overrule")
            for line in event.get("withdrawn_lines" if event["kind"] == "recheck" else "lines", [])}
    paired = list(enumerate(begin_files(events)))
    returns = [(i, event, named) for i, (event, named) in paired if event["kind"] == "agent"
               and event.get("task") == task and (named or "") not in replies and not event.get("wrong_report")
               and ("-recheck" not in os.path.basename(named or "")
                    or event.get("agent") == "security-reviewer-agent")]
    first = {}
    for i, event, _ in returns:
        for line in event.get("behaviour_lines", []):
            first.setdefault(line, i)
    held = []
    for i, event, _ in returns:
        if any(later["kind"] == "red" and later.get("task") == task for later in events[i + 1:]):
            continue
        texts = event.get("behaviour_text") or event.get("behaviour_lines", [])
        held += [(event.get("agent"), text) for line, text in zip(event.get("behaviour_lines", []), texts)
                 if first[line] == i and line not in gone]
    return held


def behaviour_notes(events, task):
    """Return one line for each open behaviour finding of a task."""
    return [f"open behaviour finding of {task} ({agent}), no red record after its return: {text[:100]}"
            for agent, text in open_behaviour(events, task)]


def behaviour_refusal(events, task):
    """Return why a task cannot close, or '' when every behaviour finding of its reviewers has a red test after it."""
    held = open_behaviour(events, task)
    if not held:
        return ""
    return (f"{len(held)} behaviour finding(s) of {task} have no red record after the reviewer's return that raised "
            "them; write the new test in a [nnn] T[nn] tests: commit, run it red on the unfixed code, record it "
            "('record red'), then fix; a general reviewer's finding that needs no test is overruled with a "
            "reason ('overrule'), a security finding never")


def reply_refusal(args, events, reply_rel, answered):
    """Return why the reply is not a real reviewer run after the send-back, or '' when the run log shows one."""
    ends = []
    for i, event in enumerate(events):
        if (event["kind"] == "start" and event.get("findings_file") == reply_rel
                and event.get("agent") == "reviewer-agent" and event.get("task") == args.task):
            ends += [j for j in range(i + 1, len(events)) if events[j]["kind"] == "agent"
                     and all(events[j].get(name) == event.get(name) for name in ("stage", "agent", "task"))][:1]
    if not ends:
        return f"the run log has no begin and end of the reviewer agent for {args.task} that saved {reply_rel}"
    end = max(ends)
    sent = {line for i, event in enumerate(events) if event["kind"] == "send-back" and event["task"] == args.task
            and i < end for line in event.get("lines", [])}
    unsent = [line for line in answered if hashlib.sha1(line.encode()).hexdigest() not in sent]
    if unsent:
        return f"no send-back recorded before the reviewer's end for: {unsent[0][:80]!r}"
    return ""


def split_reply(line):
    """Return (original line, evidence, withdrawn) for a reply line; evidence is '' when it carries none."""
    row = WITHDRAWN_ROW.match(line)
    if row:
        return row.group(1), "", True
    head, _, evidence = line.partition(EVIDENCE_MARK)
    return head.strip(), evidence.strip(), False


def recheck(args):
    """Check a reviewer's reply to blocking findings sent back once, then record how many it withdrew or kept."""
    for label, path in (("findings", args.findings), ("reply", args.reply)):
        if not REVIEW_FILE.fullmatch(os.path.basename(path)):
            print(f"recheck: REFUSED, nothing recorded (--{label} {os.path.basename(path)} is not a general reviewer "
                  "findings file, findings-review*.md; only those findings are ever withdrawn)")
            return 1
    refusal = pack_item_refusal(args)
    if refusal:
        print(f"recheck: REFUSED, nothing recorded ({refusal})")
        return 1
    original = blocking_lines(read_text(args.findings))
    events = load_or_empty(args.spec_dir)
    done = {line for event in events if event["kind"] == "recheck" and event["task"] == args.task
            for line in event.get("lines", [])}
    withdrawn, stood = [], []
    for number, raw in enumerate(file_lines(read_text(args.reply)), 1):
        line = raw.strip()
        if not line or COUNT_LINE.match(line):
            continue
        text, evidence, is_withdrawn = split_reply(line)
        match = text if text in original else None
        if match is None or (not is_withdrawn and not evidence):
            print(f"recheck: REFUSED, nothing recorded (reply line {number} is neither 'withdrawn: ' plus a blocking "
                  f"line of {args.findings}, whole, nor that line whole, then '{EVIDENCE_MARK.strip()} ' and "
                  f"your evidence: {line[:80]!r})")
            return 1
        if SECURITY_WORD.search(match):
            print(f"recheck: REFUSED, nothing recorded (reply line {number} answers a security finding)")
            return 1
        if hashlib.sha1(match.encode()).hexdigest() in done or match in withdrawn + stood:
            print(f"recheck: REFUSED, nothing recorded (reply line {number}: that finding was already answered once)")
            return 1
        (withdrawn if is_withdrawn else stood).append(match)
    if not withdrawn and not stood:
        print("recheck: REFUSED, nothing recorded (the reply answers no finding; the findings stay routed)")
        return 1
    answered = withdrawn + stood
    reply_rel = findings_rel(args.spec_dir, os.path.realpath(args.reply))
    refusal = reply_refusal(args, events, reply_rel, answered)
    if refusal:
        print(f"recheck: REFUSED, nothing recorded ({refusal})")
        return 1
    add_event(args.spec_dir, "recheck", {
        "task": args.task, "sent_back": len(answered), "withdrawn": len(withdrawn), "stood": len(stood),
        "reply": reply_rel, "lines": [digest(line) for line in answered],
        "withdrawn_lines": [digest(line) for line in withdrawn], "pack_item": args.pack_item})
    print(f"recheck: recorded {len(withdrawn)} withdrawn, {len(stood)} stood; an unanswered finding stays routed")
    return 0


def send_back(args):
    """Record the blocking findings sent back to their reviewer, before the reviewer's reply exists."""
    if not REVIEW_FILE.fullmatch(os.path.basename(args.findings)):
        print("send-back: REFUSED, nothing recorded (only findings-review*.md findings are sent back)")
        return 1
    rows = blocking_lines(read_text(args.findings))
    events = load_or_empty(args.spec_dir)
    earlier = {line for event in events if event["kind"] == "send-back" and event["task"] == args.task
               for line in event["lines"]}
    chosen = []
    for number in args.row:
        if not 1 <= number <= len(rows):
            print(f"send-back: REFUSED, nothing recorded ({args.findings} has {len(rows)} blocking row(s), "
                  f"not {number})")
            return 1
        chosen.append(rows[number - 1])
    hashes = [hashlib.sha1(line.encode()).hexdigest() for line in chosen]
    if any(SECURITY_WORD.search(line) for line in chosen) or len(set(hashes)) != len(hashes) or earlier & set(hashes):
        print("send-back: REFUSED, nothing recorded (a security finding, a repeated row, "
              "or a row already sent back once)")
        return 1
    add_event(args.spec_dir, "send-back", {"task": args.task, "sent_back": len(hashes), "lines": hashes})
    print(f"send-back: recorded {len(hashes)} finding(s) for {args.task}")
    return 0


def overrule(args):
    """Record that the orchestrator agent overrules a general reviewer's behaviour finding, with the reason."""
    if not REVIEW_FILE.fullmatch(os.path.basename(args.findings)):
        print("overrule: REFUSED, nothing recorded (only a findings-review*.md finding is overruled)")
        return 1
    if not args.why.strip():
        print("overrule: REFUSED, nothing recorded (--why is the reason, in words)")
        return 1
    folder = os.path.realpath(os.path.join(args.spec_dir, ".run", "handoff", args.task))
    if not os.path.realpath(args.findings).startswith(folder + os.sep):
        print(f"overrule: REFUSED, nothing recorded (--findings is a file in {folder})")
        return 1
    rows = blocking_lines(read_text(args.findings))
    events = load_or_empty(args.spec_dir)
    chosen = []
    for number in args.row:
        if not 1 <= number <= len(rows):
            print(f"overrule: REFUSED, nothing recorded ({args.findings} has {len(rows)} blocking row(s), "
                  f"not {number})")
            return 1
        chosen.append(rows[number - 1])
    hashes = [digest(line) for line in chosen]
    returns = [event for event in events if event["kind"] == "agent" and event.get("task") == args.task]
    carried = {line for event in returns if event.get("agent") != "security-reviewer-agent"
               for line in event.get("behaviour_lines", [])}
    secured = {line for event in returns if event.get("agent") == "security-reviewer-agent"
               for line in event.get("behaviour_lines", [])}
    if any(SECURITY_WORD.search(line) or mark_of(line) != "behaviour" for line in chosen) \
            or len(set(hashes)) != len(hashes) or not set(hashes) <= carried or set(hashes) & secured:
        print("overrule: REFUSED, nothing recorded (only a behaviour row a recorded return of this task carried is "
              "overruled, once; a security finding never)")
        return 1
    add_event(args.spec_dir, "overrule", {"task": args.task, "why": args.why, "lines": hashes})
    print(f"overrule: recorded {len(hashes)} behaviour finding(s) for {args.task}")
    return 0


def load_or_empty(spec_dir):
    """Return the run log's events, or none when there is no log yet."""
    return load(spec_dir) if os.path.exists(log_path(spec_dir)) else []


def triage(args):
    """Check the branch review's verdict on each rolled-up non-blocking line, then record the counts."""
    handoff = os.path.join(args.spec_dir, ".run", "handoff", "branch")
    rolled = [line for line in read_text(os.path.join(handoff, "non-blocking.md")).splitlines() if line.strip()]
    said = [(number, line.strip()) for number, line in enumerate(
        read_text(os.path.join(handoff, "triage.md")).splitlines(), 1) if line.strip()]
    for number, line in said:
        if not VERDICT_LINE.match(line):
            print(f"triage: REFUSED, nothing recorded (triage.md line {number} is not 'fix before merge:' or "
                  f"'leave:' followed by the finding: {line[:80]!r})")
            return 1
    if len(said) != len(rolled):
        print(f"triage: REFUSED, nothing recorded (non-blocking.md has {len(rolled)} line(s), "
              f"triage.md has {len(said)} verdict(s); one verdict for each, in order)")
        return 1
    for (number, line), roll in zip(said, rolled):
        allowed = re.escape(roll.strip()) + r"(?: \|\| reason: \S.*)?"
        if not re.fullmatch(allowed, line.partition(":")[2].strip()):
            print(f"triage: REFUSED, nothing recorded (triage.md line {number} does not carry the roll-up line "
                  f"at its position, "
                  f"as its whole text or then ' || reason: [text]' and nothing else: {roll.strip()[:80]!r})")
            return 1
    fix = sum(1 for _, line in said if line.lower().startswith("fix"))
    add_event(args.spec_dir, "triage", {"total": len(said), "fix": fix, "leave": len(said) - fix})
    print(f"triage: recorded {len(said)} verdict(s): {fix} fix before merge, {len(said) - fix} leave")
    return 0


TASK_STATES = ("not-started", "in-progress", "done", "failed", "blocked")
HEAD_FIELDS = ("Production repo", "Branch", "Head commit", "Pushed", "Stage", "State", "Build↔verify cycle",
               "Verification", "Pull request", "Merge policy")
TASK_HEADING = re.compile(r"^### (T\d+)\b.*$", re.MULTILINE)
RULED_OUT = "Ruled out:"
RULED_SAME = "same failing output after a fix round"
RULED_LIMIT = 300
RULED_SHOWN = 50


def progress_path(spec_dir):
    """Return the path of progress.md inside the spec folder's working files."""
    return os.path.join(spec_dir, ".run", "progress.md")


def read_progress(spec_dir):
    """Return (header fields, in-progress text, task rows by ID) of the progress.md already there; empty when none."""
    text = read_or_empty(progress_path(spec_dir))
    fields, busy, tasks = {}, "", {}
    for line in text.splitlines():
        if line == RULED_OUT:
            break
        if line.startswith("- In progress:"):
            busy = line.split(":", 1)[1].strip()
        elif line.startswith("- "):
            for part in line[2:].split(" · "):
                label, _, value = part.partition(":")
                if label.strip() in HEAD_FIELDS:
                    fields[label.strip()] = value.strip()
    for cells in table_rows(text.splitlines()):
        if re.match(r"^T\d+$", cells[0]) and len(cells) >= 7:
            tasks[cells[0]] = cells[1:7]
    return fields, busy, tasks


def escaped(text):
    """Return the text with each control, format (bidi, zero-width) and line-break character as a visible escape."""
    return "".join(f"\\u{ord(c):04x}" if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") else c
                   for c in text)


def read_ruled_out(spec_dir):
    """Return the escaped lines of the Ruled out: block of the progress.md already there, unparseable ones too."""
    found, inside = [], False
    for line in read_or_empty(progress_path(spec_dir)).splitlines():
        if line == RULED_OUT:
            inside = True
        elif inside and line.strip() and line != "none":
            found.append(escaped(line))
    return found


def ruled_out_line(task, value, text):
    """Return one block line: the task, the failing output's fingerprint or none, and the reason on one line."""
    return f"- {task} | {value or 'none'} | {escaped(' '.join(text.split()))[:RULED_LIMIT]}"


def repeated_fingerprints(events):
    """Return (task, fingerprint) for each failing output a task met again after a fix round, in log order."""
    seen, rounds, found = {}, {}, []
    for event in events:
        task = event.get("task")
        if event["kind"] == "fix-round":
            for key in ([task] if task else list(seen)):
                rounds[key] = rounds.get(key, 0) + 1
        elif event["kind"] == "fingerprint":
            value = event.get("fingerprint")
            if task in seen and seen[task][0] == value and rounds.get(task, 0) > seen[task][1]:
                if (task, value) not in found:
                    found.append((task, value))
            seen[task] = (value, rounds.get(task, 0))
    return found


def ruled_out_block(spec_dir, events, args):
    """Return the block lines: those already in the file, then the repeats the log shows, then the one given now."""
    lines = read_ruled_out(spec_dir)
    added = [ruled_out_line(task, value, RULED_SAME) for task, value in repeated_fingerprints(events)
             if re.match(r"^T\d+$", str(task)) and re.match(r"^[0-9a-f]{16}$", str(value))]
    if args.ruled_out:
        added.append(ruled_out_line(args.task, args.fingerprint, args.ruled_out))
    return lines + [line for line in dict.fromkeys(added) if line not in lines]


def live_facts(repo):
    """Return the production key, branch, short head commit and whether the head is pushed, as git says now."""
    if loop_folder.mode(repo):
        return loop_folder.facts(repo)
    root = loop_paths.production_root(repo)
    if root is None:
        stop(f"{os.path.abspath(repo)} is not inside a git repository")
    head = loop_paths.git(root, "rev-parse", "--short=7", "HEAD") or "none"
    upstream = loop_paths.git(root, "rev-parse", "@{u}")
    pushed = "yes" if upstream and upstream == loop_paths.git(root, "rev-parse", "HEAD") else "no"
    return {"Production repo": loop_paths.project_key(root),
            "Branch": loop_paths.git(root, "rev-parse", "--abbrev-ref", "HEAD") or "none",
            "Head commit": head, "Pushed": pushed}


def plan_tasks(spec_dir):
    """Return (task ID, After, path) for each task of plan.md, in plan order; none when there is no plan."""
    text = read_or_empty(os.path.join(spec_dir, "plan.md"))
    found = []
    for match in TASK_HEADING.finditer(text):
        body = text[match.end():].split("\n### ", 1)[0]
        after = re.search(r"After:\s*\[?([^\]·\n]*)", body)
        path = re.search(r"→\s*\[?(small|full)", body)
        found.append((match.group(1), after.group(1).strip() if after else "", path.group(1) if path else ""))
    return found


def task_table(spec_dir, events, previous, args):
    """Return the task table rows: plan order, state kept from before, 'done' from the run log, then --state."""
    logged = {event["task"]: event for event in events if event["kind"] == "task"}
    order = [item[0] for item in plan_tasks(spec_dir)] or sorted(previous)
    after = {name: follows for name, follows, _ in plan_tasks(spec_dir)}
    planned = {name: way for name, _, way in plan_tasks(spec_dir)}
    if args.task and args.task not in order:
        order.append(args.task)
    rows = []
    for name in order:
        old = previous.get(name, [after.get(name, ""), planned.get(name, ""), "not-started", "", "", ""])
        event = logged.get(name)
        state = "done" if event else old[2]
        if name == args.task and args.state:
            state = args.state
        rounds = sum(1 for other in events if other["kind"] == "fix-round" and other.get("task") == name)
        note = args.note if name == args.task and args.note is not None else old[5]
        commit = ", ".join(event.get("commit", [])) if event else old[3]
        way = event["path"] if event else (old[1] or planned.get(name, ""))
        rows.append(f"| {name} | {old[0] or after.get(name, '')} | {way} | {state} | {commit} | "
                    f"{rounds if rounds or event else old[4]} | {note} |")
    return rows


def compare_progress(args):
    """Print what progress.md says against what git says; exit 1 for each difference."""
    fields, _, _ = read_progress(args.spec_dir)
    if not fields:
        print(f"progress: no {progress_path(args.spec_dir)}; start from the first stage")
        return 1
    live = live_facts(args.repo)
    ruled = read_ruled_out(args.spec_dir)
    differ = [f"{name.lower()}: progress.md says {fields.get(name, 'nothing')}, the repo has {live[name]}"
              for name in ("Branch", "Head commit", "Pushed")
              if not (fields.get(name, "")[:7] == live[name][:7] if name == "Head commit"
                      else fields.get(name) == live[name])]
    if differ:
        print(f"progress: DIFFERS ({len(differ)}); the repo is right, run 'progress' to correct the file")
        for line in differ:
            print(f"- {line}")
    else:
        print(f"progress: matches the repo (branch {live['Branch']}, head {live['Head commit']}, "
              f"pushed {live['Pushed']}); stage {fields.get('Stage', '?')}, "
              f"pull request {fields.get('Pull request', 'none')}")
    if ruled:
        print(f"{RULED_OUT} ({len(ruled)}); hand the task's lines to the implementer that resumes it")
        if len(ruled) > RULED_SHOWN:
            print(f"{len(ruled) - RULED_SHOWN} earlier lines in {progress_path(args.spec_dir)}")
        print("\n".join(ruled[-RULED_SHOWN:]))
    return 1 if differ else 0


def progress(args):
    """Render .run/progress.md from the run log, git and the last file; fields not given are kept from the last."""
    if args.compare:
        return compare_progress(args)
    if (args.state or args.note) and not args.task:
        stop("--state and --note need --task")
    if args.state and args.state not in TASK_STATES:
        stop(f"--state is one of {', '.join(TASK_STATES)}")
    if args.ruled_out is not None and not (re.match(r"^T\d+$", args.task or "") and args.ruled_out.strip()):
        stop("--ruled-out needs --task T[nn] and the approach with its reason")
    if args.fingerprint and not (args.ruled_out and re.match(r"^[0-9a-f]{16}$", args.fingerprint)):
        stop("--fingerprint is the 16 hex characters 'fingerprint' printed, and goes with --ruled-out")
    with budget_lock(args.spec_dir, "progress.lock"):
        return write_progress(args)


def write_progress(args):
    """Read the last file, the run log and git, and write the new progress.md; the caller holds the lock."""
    old, busy, previous = read_progress(args.spec_dir)
    events = load(args.spec_dir) if os.path.exists(log_path(args.spec_dir)) else []
    live = live_facts(args.repo)
    stage = args.stage or old.get("Stage")
    if not stage:
        stop("progress needs --stage the first time")
    head = live["Head commit"]
    kept = old.get("Verification", "none")
    verification = args.verification or kept.split(" for ")[0]
    commit = head if verification == "current" else kept.rsplit(" ", 1)[-1]
    verified = "none" if verification == "none" else f"{verification} for commit {commit}"
    number = re.match(r"\d+", os.path.basename(os.path.abspath(args.spec_dir)))
    number = feature_name(args.spec_dir) or (number.group() if number else None)
    doing = args.in_progress if args.in_progress is not None else busy or "nothing"
    rows = task_table(args.spec_dir, events, previous, args)
    ruled = ruled_out_block(args.spec_dir, events, args)
    lines = [
        f"# Progress {number or '[feature]'}",
        "",
        f"- Production repo: {live['Production repo']} · Branch: {live['Branch']} · Head commit: {head} "
        f"· Pushed: {live['Pushed']}",
        f"- Stage: {stage} · State: {args.run_state or old.get('State', 'running')} "
        f"· Build↔verify cycle: {args.cycle or old.get('Build↔verify cycle', '0 of 2').split(' ')[0]} of 2",
        f"- Verification: {verified} · Pull request: {args.pr or old.get('Pull request', 'none')} "
        f"· Merge policy: {args.merge_policy or old.get('Merge policy', 'not decided')}",
        f"- In progress: {doing}",
        "",
        "| Task | After | Path | State | Commit | Rounds | Notes |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *rows,
        "",
        f"States: {' · '.join(TASK_STATES)}",
        "",
        RULED_OUT,
        *(ruled or ["none"]),
    ]
    os.makedirs(os.path.dirname(progress_path(args.spec_dir)), exist_ok=True)
    write_atomic(progress_path(args.spec_dir), "\n".join(lines) + "\n")
    finished = sum(1 for row in rows if "| done |" in row)
    print(f"progress: wrote {progress_path(args.spec_dir)}: stage {stage}, {finished} of {len(rows)} task(s) done, "
          f"head {head}, pushed {live['Pushed']}")
    return 0


def main(argv=None):
    """Run record, write, budget or findings; exit 0 when done, 1 when a limit or count is not met, 2 on bad input."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="append one event to .run/run-log.jsonl")
    rec.add_argument("spec_dir", help="the spec folder in the specs repo")
    special = {"fingerprint", "triage", "recheck", "send-back", "overrule", "repair"}
    rec.add_argument("kind", choices=sorted(set(REQUIRED) - special),
                     help="cancelled: a started agent you stopped before it returned; stage: a stage that ran")
    rec.add_argument("--stage", choices=STAGES)
    rec.add_argument("--agent", help="agent name, for example reviewer-agent")
    rec.add_argument("--task", help="task ID, for example T01")
    rec.add_argument("--why", help="skip: why the agent was not started")
    rec.add_argument("--blocking", type=whole, help="agent: blocking findings it returned")
    rec.add_argument("--non-blocking", type=whole, help="agent: non-blocking findings it returned")
    rec.add_argument("--tokens", type=whole, help="agent: tokens the tool reported for the run; omit if none")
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
    rec.add_argument("--repo", default=".", help="task: the production repo (default: current directory)")
    rec.add_argument("--policies", help="guardrails: the armed policies, or 'none (instructions only)'")
    rec.add_argument("--test", help="red: the locked test, file and name")
    rec.add_argument("--output", help="red: the runner's own failing line for that test, observed in step 3")
    rec.add_argument("--reproduced", type=int, help="finding-check: blocking findings you reproduced (0 if none)")
    rec.add_argument("--security-routed", type=int, help="finding-check: security findings routed without reproduction")
    rec.add_argument("--sent-back", type=int, help="finding-check: findings you did not reproduce and sent back")
    rec.add_argument("--count", type=int, help="question: how many were asked in the batch (default 1)")
    rec.add_argument("--pack-item", action="append", help="finding-check: the check-pack item of a finding; repeat")
    rec.set_defaults(run=record)
    wri = commands.add_parser("write", help="write run-summary.md from the run log")
    wri.add_argument("spec_dir", help="the spec folder in the specs repo")
    wri.add_argument("--result", default="[merged #PR | PR open #PR | stopped: reason]")
    wri.add_argument("--ci", default="[runs, failures fixed]")
    wri.add_argument("--left-open", default="[list]")
    wri.add_argument("--plugin-dir", default=PLUGIN_DIR, help="the plugin folder the Tool line reads")
    wri.set_defaults(run=write)
    bud = commands.add_parser("budget", help="compare the run so far with its budget; exit 1 when a limit is reached")
    bud.add_argument("spec_dir", help="the spec folder in the specs repo")
    bud.add_argument("--runs", type=whole, help="agent runs allowed; may only lower the settings file's limit")
    bud.add_argument("--tokens", type=whole, help="tokens allowed; may only lower the settings file's limit")
    bud.add_argument("--settings", help="the settings file (default: engineering-loop.md beside the spec folder)")
    bud.set_defaults(run=budget)
    fnd = commands.add_parser("findings", help="check a saved findings file against the agent's own count line")
    fnd.add_argument("file", help="the findings file saved from an agent's reply")
    fnd.set_defaults(run=findings)
    bgn = commands.add_parser("begin", help="check the budget, then record an agent's start; exit 1 if reached")
    end_ = commands.add_parser("end", help="record an agent's return; with --findings-file check its count first")
    sav = commands.add_parser("save-findings", help="save a findings reply read from stdin to the file begin named")
    for command in (bgn, end_):
        command.add_argument("spec_dir", help="the spec folder in the specs repo")
        command.add_argument("--stage", choices=STAGES, required=True)
        command.add_argument("--agent", required=True, help="agent name, for example reviewer-agent")
        command.add_argument("--task", help="task ID, for example T01")
        command.add_argument("--model", help="the model the agent was started with, or 'inherit'")
        command.add_argument("--findings-file", help=(
            "begin: the one findings-*.md under [spec-folder]/.run/handoff/ the agent may save; end: the saved file, "
            "its count is checked and recorded"))
    sav.add_argument("spec_dir", help="the spec folder in the specs repo")
    sav.add_argument("file", help="the exact findings file the orchestrator gave you")
    sav.set_defaults(run=save_findings)
    rpr = commands.add_parser("repair", help="drop a cut last line of the run log; say which")
    rpr.add_argument("spec_dir", help="the spec folder in the specs repo")
    rpr.set_defaults(run=repair)
    bgn.add_argument("--runs", type=whole, help="agent runs allowed; may only lower the settings file's limit")
    bgn.add_argument("--tokens", type=whole, help="tokens allowed; may only lower the settings file's limit")
    bgn.add_argument("--settings", help="the settings file (default: engineering-loop.md beside the spec folder)")
    bgn.set_defaults(run=begin)
    end_.add_argument("--tokens", type=whole, help="tokens the tool reported for the run; omit if none")
    end_.add_argument("--wrong-report", action="store_true", help="your own check showed its report was wrong")
    end_.add_argument("--amend", action="store_true",
                      help="record no return; mark the latest one of this agent a wrong report (--wrong-report)")
    end_.add_argument("--blocking", type=whole, help="blocking findings, when there is no findings file")
    end_.add_argument("--non-blocking", type=whole, help="non-blocking findings, when there is no findings file")
    end_.set_defaults(run=end)
    fpr = commands.add_parser("fingerprint", help="record a task's failure fingerprint; exit 1 on the same one twice")
    fpr.add_argument("spec_dir", help="the spec folder in the specs repo")
    fpr.add_argument("--task", required=True, help="task ID, for example T01")
    fpr.add_argument("--file", help="the failing check output (default: stdin)")
    fpr.set_defaults(run=fingerprint)

    tri = commands.add_parser("triage", help="check the branch review verdicts on non-blocking lines")
    tri.add_argument("spec_dir", help="the spec folder in the specs repo")
    tri.set_defaults(run=triage)
    snd = commands.add_parser("send-back", help="record blocking findings sent back to their reviewer, at send time")
    snd.add_argument("spec_dir", help="the spec folder in the specs repo")
    snd.add_argument("--task", required=True, help="task ID, for example T01")
    snd.add_argument("--findings", required=True, help="the findings file the findings came from")
    snd.add_argument("--row", type=int, action="append", required=True, help="a blocking row number (1 is the first)")
    snd.set_defaults(run=send_back)
    rck = commands.add_parser("recheck", help="check a reviewer's reply to findings sent back once; record withdrawals")
    rck.add_argument("spec_dir", help="the spec folder in the specs repo")
    rck.add_argument("--task", required=True, help="task ID, for example T01")
    rck.add_argument("--findings", required=True, help="the findings file the sent-back findings came from")
    rck.add_argument("--reply", required=True, help="the findings file the reviewer saved as its reply")
    rck.add_argument("--pack-item", action="append", help="the check-pack item of a withdrawn finding; repeat")
    rck.set_defaults(run=recheck)
    ovr = commands.add_parser("overrule", help="record that a behaviour finding needs no new test, with the reason")
    ovr.add_argument("spec_dir", help="the spec folder in the specs repo")
    ovr.add_argument("--task", required=True, help="task ID, for example T01")
    ovr.add_argument("--findings", required=True, help="the findings file the finding came from")
    ovr.add_argument("--row", type=int, action="append", required=True, help="a blocking row number (1 is the first)")
    ovr.add_argument("--why", required=True, help="why no test is needed, in words")
    ovr.set_defaults(run=overrule)
    red = commands.add_parser("red-runs", help="print the red runs recorded for the locked tests")
    red.add_argument("spec_dir", help="the spec folder in the specs repo")
    red.set_defaults(run=red_runs)

    prg = commands.add_parser("progress", help="render .run/progress.md from the run log and git")
    prg.add_argument("spec_dir", help="the spec folder in the specs repo")
    prg.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    prg.add_argument("--stage", choices=STAGES, help="the stage now running (kept from the last file when omitted)")
    prg.add_argument("--run-state", help="running, or 'stopped: reason'")
    prg.add_argument("--cycle", type=int, help="build-verify cycle number")
    prg.add_argument("--verification", choices=("none", "current", "stale"))
    prg.add_argument("--pr", help="the pull request number")
    prg.add_argument("--merge-policy", help="the merge policy line")
    prg.add_argument("--in-progress", help="the one operation started and not yet confirmed; 'nothing' clears it")
    prg.add_argument("--task", help="task ID whose state or note is set")
    prg.add_argument("--state", help=f"that task's state: {', '.join(TASK_STATES)}")
    prg.add_argument("--note", help="that task's note")
    prg.add_argument("--ruled-out", help="an approach tried and ruled out, with its reason; needs --task")
    prg.add_argument("--fingerprint", help="the failing output's fingerprint for --ruled-out")
    prg.add_argument("--compare", action="store_true", help="compare the file with git; write nothing")
    prg.set_defaults(run=progress)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
