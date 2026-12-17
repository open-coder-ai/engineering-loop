"""The rows of run-summary.md that are counts over the run log: filled by `write`, so no agent has to count them."""
import os
import re

from collect_run_summary_log import MODEL_GROUPS, STAGES
from loop_md import read_text

STAGE_ROW = re.compile(r"^\| (spec|plan|build|verify|ship) \|")
PLACEHOLDER = re.compile(r"\[[^\]\n]*\]")
HEADING = re.compile(r"^# Spec (.+)$", re.MULTILINE)
DEFAULT_RESULT = "[merged #PR | PR open #PR | stopped: reason]"


def tokens_text(runs):
    """Return a stage row's Spend cell: the token sum and how many runs measured it, or unmeasured."""
    if not runs:
        return ""
    measured = [event["tokens"] for event in runs if type(event.get("tokens")) is int]
    if not measured:
        return "unmeasured"
    more = f" ({len(measured)} of {len(runs)} agent runs measured)" if len(measured) < len(runs) else ""
    return f"{sum(measured):,} tokens{more}"


def stage_row(stage, events):
    """Return one stage's table row, counted from the events of that stage."""
    mine = [event for event in events if event.get("stage") == stage]
    runs = [event for event in mine if event["kind"] == "agent"]
    names = list(dict.fromkeys(event["agent"] for event in runs))
    ran = ", ".join(f"{name} ×{sum(1 for event in runs if event['agent'] == name)}" for name in names)
    if not ran and any(event["kind"] == "stage" for event in mine):
        ran = "none"
    skipped = ", ".join(f"{event['agent']} ({event['why']})" for event in mine
                        if event["kind"] == "skip" and event["agent"] not in names)
    found = ", ".join(
        f"{name} {sum(e.get('blocking', 0) for e in runs if e['agent'] == name)} / "
        f"{sum(e.get('non_blocking', 0) for e in runs if e['agent'] == name)}" for name in names)
    wrong = str(sum(1 for event in runs if event.get("wrong_report"))) if runs else ""
    rounds = str(sum(1 for event in mine if event["kind"] == "fix-round")) if mine else ""
    cells = [stage, ran, skipped, found, wrong, rounds, tokens_text(runs)]
    return "|" + "".join(f" {cell} |" if cell else " |" for cell in cells)


def chosen_models(spec_dir):
    """Return the models the run was given (run_models.py record: .run/models.json), or {} when none were recorded."""
    if not spec_dir:
        return {}
    import run_models
    return run_models.load(spec_dir)


def models_line(events, spec_dir=None):
    """Return the Models line: the lead's model, then for each group the one model on its agents' start and agent
    events, `mixed (a, b)` for several. A group with no such event shows the model the run was given for it
    (`m (chosen, none ran)`), else `not recorded`."""
    chosen = chosen_models(spec_dir)

    def word(seen, group):
        """Return what the line says of one group's models."""
        if seen:
            return seen[0] if len(seen) == 1 else f"mixed ({', '.join(seen)})"
        return f"{chosen[group]} (chosen, none ran)" if chosen.get(group) else "not recorded"

    leads = list(dict.fromkeys(event["model"] for event in events if event["kind"] == "lead" and event.get("model")))
    parts = ["lead " + word(leads, "lead")]
    for group, names in MODEL_GROUPS.items():
        seen = list(dict.fromkeys(event["model"] for event in events if event["kind"] in ("start", "agent")
                                  and event.get("agent") in names and event.get("model")))
        parts.append(f"{group} " + word(seen, group))
    return "- Models: " + " · ".join(parts)


def decisions_text(spec_dir):
    """Return the Decisions count text from plan.md's table: `3 (1 low confidence: D2)`, or None without a plan."""
    try:
        text = read_text(os.path.join(spec_dir, "plan.md"))
    except (OSError, SystemExit):
        return None
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in text.splitlines()
            if re.match(r"^\|\s*D\d+\s*\|", line)]
    low = [row[0] for row in rows if len(row) > 4 and row[4].lower() == "low"]
    return f"{len(rows)} ({len(low)} low confidence" + (f": {', '.join(low)})" if low else ")")


def list_line(label, events, kind, field, empty):
    """Return `- label: ` and the events' field values, or the empty text."""
    values = [event[field] for event in events if event["kind"] == kind and event.get(field)]
    return f"- {label}: " + (", ".join(values) if values else empty)


def counted_lines(events):
    """Return the Non-blocking, Blocking tested, PLAN GAPs and Run log repairs lines, counted from the events."""
    total = sum(event.get("non_blocking", 0) for event in events if event["kind"] == "agent")
    triage = [event for event in events if event["kind"] == "triage"]
    verdicts = (f"branch review verdicts on {triage[-1]['total']}: {triage[-1]['fix']} fix before merge, "
                f"{triage[-1]['leave']} leave" if triage else "branch review verdicts: none recorded")
    lines = [f"- Non-blocking findings: {total} returned · {verdicts}"]
    tested = [event for event in events if event["kind"] in ("finding-check", "recheck", "send-back")]

    def total_of(kind, name):
        """Return the sum of a field over the events of a kind."""
        return sum(event.get(name, 0) for event in events if event["kind"] == kind)

    lines.append("- Blocking findings tested: " + (
        f"{total_of('finding-check', 'reproduced')} reproduced, {total_of('finding-check', 'security_routed')} "
        f"security routed without reproduction, {total_of('send-back', 'sent_back')} sent back to their reviewer "
        f"once, {total_of('recheck', 'withdrawn')} withdrawn by their reviewer, {total_of('recheck', 'stood')} "
        "stood with evidence" if tested else "none recorded"))
    gaps = {}
    for event in events:
        if event["kind"] == "plan-gap":
            gaps[event["task"]] = gaps.get(event["task"], 0) + 1
    lines.append("- PLAN GAPs: " + (", ".join(f"{task} ×{n}" for task, n in sorted(gaps.items())) or "none recorded"))
    repairs = [f"line {event['line']}, {event['dropped_bytes']} bytes dropped (sha256 {event['dropped_sha256'][:12]})"
               for event in events if event["kind"] == "repair"]
    lines.append("- Run log repairs: " + ("; ".join(repairs) or "none recorded"))
    return lines


def guardrails_line(events):
    """Return the Guardrails line from the last `guardrails` event, else `not recorded`."""
    last = [event for event in events if event["kind"] == "guardrails"]
    return f"- Guardrails: {last[-1]['policies'] if last else 'not recorded'}"


def fill_rows(text, events, spec_dir, result):
    """Return the summary text with every row that is a count over the log filled: the stage rows, the Questions and
    Decisions line, the Models, Guardrails, Non-blocking, Blocking tested, PLAN GAPs and Run log repairs lines, and the
    heading and Result line. Task rows, the refusal table and Duplicate findings stay as they were."""
    count = sum(event.get("count") or 1 for event in events if event["kind"] == "question")
    decisions = decisions_text(spec_dir)
    first, last = (events[0]["time"], events[-1]["time"]) if events else ("unmeasured", "unmeasured")
    counted = {"- Models:": models_line(events, spec_dir), "- Guardrails:": guardrails_line(events)}
    counted.update({line.split(":")[0] + ":": line for line in counted_lines(events)})
    out = []
    try:
        title = HEADING.search(read_text(os.path.join(spec_dir, "spec.md")))
    except (OSError, SystemExit):
        title = None
    for line in text.splitlines():
        stage = STAGE_ROW.match(line)
        key = next((mark for mark in counted if line.startswith(mark)), None)
        if stage:
            line = stage_row(stage.group(1), events)
        elif key:
            line = counted[key]
        elif line.startswith("- Result:"):
            held = re.match(r"- Result: (.*?) · Started ", line)
            kept = held.group(1) if held and not held.group(1).startswith("[") else None
            line = f"- Result: {result or kept or DEFAULT_RESULT} · Started {first} · Finished {last}"
        elif line.startswith("- Questions asked of the user:") and decisions is not None:
            line = f"- Questions asked of the user: {count} · Decisions made: {decisions}"
        elif line.startswith("# Run summary") and "[" in line:
            name = title.group(1).strip() if title else os.path.basename(spec_dir.rstrip("/" + os.sep))
            line = f"# Run summary {name}"
        out.append(line)
    return "\n".join(out) + "\n"


def unfilled(text, template):
    """Return the template's placeholders (`[n]`, `[title]`, ...) that the text still holds, in first-seen order."""
    held = dict.fromkeys(PLACEHOLDER.findall(template))
    return [mark for mark in held if mark in text]


__all__ = ("fill_rows", "unfilled", "stage_row", "models_line", "STAGES")
