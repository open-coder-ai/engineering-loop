"""Close a background agent's start in the run log from its completion notice in the session transcript."""
import json
import os
import re

from run_log_notice import blocks, notices

AGENT_ID = re.compile(r"agent[_ ]?id[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_-]+)", re.IGNORECASE)
CLOSED = "background-closed.json"
CALLS = ("Agent", "Task")
COMPLETED = ("completed", "complete", "success", "succeeded")


def strings(node):
    """Return every string inside a parsed transcript line, in order."""
    if isinstance(node, str):
        return [node]
    items = node.values() if isinstance(node, dict) else node if isinstance(node, list) else ()
    return [text for item in items for text in strings(item)]


ASSISTANT_MODEL = re.compile(r'"model"\s*:\s*"([^"]+)"')


def read_transcript(path):
    """Return (the parsed lines that can matter here, the model of the latest assistant line or None); ([], None)
    when the transcript cannot be read. Only a line that names a RUN-LOG, a notice or an agent id is parsed."""
    marks = ("RUN-LOG:", "task-notification", "agentId", "agent_id")
    lines, model = [], None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"assistant"' in line[:200] and ASSISTANT_MODEL.search(line):
                    model = ASSISTANT_MODEL.search(line).group(1)
                if any(mark in line for mark in marks):
                    try:
                        lines.append(json.loads(line))
                    except ValueError:
                        continue
    except (OSError, TypeError):
        return [], None
    return [line for line in lines if isinstance(line, dict)], model


def launches(lines, read_fields):
    """Return {tool_use_id: {"fields": RUN-LOG fields, "model": the call's model, "agent_id": id or None}}."""
    found = {}
    for line in lines:
        for block in blocks(line):
            if block.get("type") == "tool_use" and block.get("name") in CALLS and isinstance(block.get("input"), dict):
                fields = read_fields(block["input"].get("prompt"))
                if fields is not None and block.get("id"):
                    found[block["id"]] = {"fields": fields, "model": block["input"].get("model"), "agent_id": None}
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in found:
                result = line.get("toolUseResult") if isinstance(line.get("toolUseResult"), dict) else {}
                said = AGENT_ID.search(" ".join(strings(block.get("content"))))
                agent_id = result.get("agentId") if isinstance(result.get("agentId"), str) else None
                found[block["tool_use_id"]]["agent_id"] = agent_id or (said.group(1) if said else None)
    return found


def closed_path(spec_dir):
    """Return the file that lists the launches already closed for a spec folder."""
    return os.path.join(spec_dir, ".run", CLOSED)


def closed_ids(spec_dir):
    """Return the launch ids already handled for the spec folder."""
    try:
        with open(closed_path(spec_dir), encoding="utf-8") as handle:
            ids = json.load(handle)
    except (OSError, ValueError):
        return []
    return [item for item in ids if isinstance(item, str)] if isinstance(ids, list) else []


def mark_closed(spec_dir, use_id):
    """Remember that a launch is handled, so no later hook records it again."""
    from loop_md import write_atomic
    write_atomic(closed_path(spec_dir), json.dumps([*closed_ids(spec_dir), use_id]) + "\n")


def matches(launch_id, launch, notice):
    """Say whether a completion notice is the one for a launch: by tool-use id, else by the agent's own id."""
    if notice["use"]:
        return notice["use"] == launch_id
    return bool(launch["agent_id"]) and notice["task"] == launch["agent_id"]


def own_start_open(spec, args, held):
    """Say whether this launch's own start (its task and findings file) is still open in held, as open_runs gives it.
    Another launch's open start of the same stage and agent does not count: a late notice must not close that one."""
    import collect_run_summary_findings as findings
    named = (findings.findings_rel(spec, findings.findings_target(spec, args.findings_file))
             if args.findings_file else None)
    return (args.task, named) in held.get((args.stage, args.agent), [])


def keep_late_tokens(spec, args, tokens):
    """The notice came after the return was recorded: when that return has no tokens, keep the notice's as a `usage`
    event after it, which the run log reader gives to the return (the log is append-only; nothing is rewritten)."""
    import collect_run_summary_findings as findings
    import collect_run_summary_log as log
    from collect_run_summary_usage import needs_late_tokens
    named = args.findings_file
    rel = findings.findings_rel(spec, findings.findings_target(spec, named)) if named else None
    if type(tokens) is int and needs_late_tokens(log.load_or_empty(spec), args.stage, args.agent, args.task, rel):
        log.add_event(spec, "usage", {"stage": args.stage, "agent": args.agent, "task": args.task, "tokens": tokens,
                                      "findings_file": rel})


def sweep(lines, read_fields, make, give_back, cancel):
    """Close every background agent in the transcript whose completion notice has arrived; return the lines to show.

    read_fields(prompt) is the hook's RUN-LOG reader and make(call, fields) its namespace builder; give_back(args, secs)
    records a return and gives (words to print, whether the start is closed); cancel(args) records a cancel."""
    import collect_run_summary_budget as budget
    import collect_run_summary_log as log
    import collect_run_summary_record as record
    held, said = launches(lines, read_fields), []
    for notice in notices(lines):
        for use_id, launch in held.items():
            spec = launch["fields"].get("spec")
            if not spec or not matches(use_id, launch, notice) or not os.path.isdir(spec):
                continue
            failed = notice["status"] not in COMPLETED
            new_word = failed and f"{use_id}!{notice['status']}" not in closed_ids(spec)  # said once per launch
            if use_id in closed_ids(spec) and not new_word and not (notice["trusted"] and notice["tokens"] is not None):
                continue
            with budget.budget_lock(spec, "background.lock"):
                if use_id in closed_ids(spec):  # the first return wins: a later notice adds only its trusted tokens
                    args = make({"tool_input": {"model": launch["model"]}}, launch["fields"])
                    keep_late_tokens(spec, args, notice["tokens"] if notice["trusted"] else None)
                    if new_word:
                        mark_closed(spec, f"{use_id}!{notice['status']}")  # said once
                        said.append(f"[{args.stage}] {args.agent.removesuffix('-agent')} reported {notice['status']} "
                                    "after it was recorded")
                    continue
                args = make({"tool_input": {"model": launch["model"]}}, launch["fields"])
                args.tokens, args.tokens_trusted = notice["tokens"], notice["trusted"]
                label = f"[{args.stage}] {args.agent.removesuffix('-agent')}"
                if not own_start_open(spec, args, record.open_runs(log.load_or_empty(spec))):
                    keep_late_tokens(spec, args, notice["tokens"])
                    mark_closed(spec, use_id)  # this launch's own start is closed: by hand or by save-findings
                    continue
                if not failed:
                    words, closed = give_back(args, None if notice["ms"] is None else notice["ms"] // 1000)
                else:
                    closed = cancel(args) == 0
                    words = f"{notice['status']} in the background; its start is cancelled"
                said.append(f"{label} {words}")
                if closed:
                    mark_closed(spec, use_id)
    return said


def launched_in_background(call):
    """Say whether the Agent call only launched the agent: it has not run yet, so its return is not this call's."""
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    reply = call.get("tool_response")
    if isinstance(reply, dict) and type(ms := reply.get("totalDurationMs")) is int and 0 <= ms <= 999_999_999:
        return False
    text = json.dumps(reply).lower() if reply is not None else ""
    return tool.get("run_in_background") is True or "async_launched" in text or "async agent launched" in text


REPLIES = ("critic-agent", "reviewer-agent", "security-reviewer-agent", "close-security-reviewer-agent")


def reply_of(call):
    """Return the agent's reply text from an Agent tool response (text blocks or a plain string), or ''."""
    reply = call.get("tool_response")
    if isinstance(reply, str):
        return reply.strip()
    content = reply.get("content") if isinstance(reply, dict) else None
    parts = content if isinstance(content, list) else []
    return "\n".join(block["text"] for block in parts
                     if isinstance(block, dict) and isinstance(block.get("text"), str)).strip()


def keep_reply(call, hook):
    """On a quick run only, save what a read-only agent returned to `[spec]/.run/reply-*`, so the lead never types it
    again; return the lines to print. The quick path's stage command reads it and refuses a bad one there."""
    if call.get("hook_event_name") != "PostToolUse" or launched_in_background(call):
        return []
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    fields = hook.run_log_line(tool.get("prompt"))
    text = reply_of(call)
    if not fields or fields.get("agent") not in REPLIES or not text or not os.path.isdir(fields.get("spec", "")):
        return []
    import quick_record
    from loop_md import write_atomic
    spec = fields["spec"]
    if not quick_record.is_quick(spec):
        return []
    name = os.path.basename(fields["findings"]) if fields.get("findings") else f"{fields['agent']}.md"
    path = os.path.join(spec, ".run", "reply-" + name)
    if os.path.islink(path):
        return [f"run-log: reply not saved, {path} is a link"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, text + "\n")
    return [f"reply saved to {path}"]


def close_finished(call, hook):
    """Close the starts of background agents whose completion notice is in the session transcript, as the hook module
    `hook` records a foreground return; return the lines to print. A fault is one line, and nothing else changes."""
    import collect_run_summary_log as log
    try:
        kept = keep_reply(call, hook)
    except BaseException as error:  # noqa: BLE001  a fault here must not stop the call
        kept = [f"run-log: reply not saved ({type(error).__name__})"]
    path = call.get("transcript_path")
    if not isinstance(path, str) or not path:
        return kept

    def cancel(args):
        """Record a cancel for the start of an agent that ended without a return; return the exit code."""
        def record(_):
            """Append the cancelled event; the result is the exit code."""
            log.add_event(args.spec_dir, "cancelled", log.given(args))
            return 0
        return hook.quiet(record, args)[0]

    def give_back(args, secs):
        """Record one background return as a foreground one is."""
        return hook.returned(args, secs, log.load_or_empty(args.spec_dir))

    try:
        lines = read_transcript(path)[0]
        return kept + (sweep(lines, hook.run_log_line, hook.arguments, give_back, cancel) if lines else [])
    except BaseException as error:  # noqa: BLE001  a fault here must not stop the call
        return [*kept, f"run-log: background returns not recorded ({type(error).__name__})"]


def note_lead(call, spec_dir, quiet):
    """Record the lead's model, read from the session transcript, when the run log has none yet."""
    import collect_run_summary_log as log
    path = call.get("transcript_path")
    if not isinstance(path, str) or not path or any(e["kind"] == "lead" for e in log.load_or_empty(spec_dir)):
        return
    model = read_transcript(path)[1]

    def record(_):
        """Append the lead event; the result is the exit code."""
        log.add_event(spec_dir, "lead", {"model": model})
        return 0

    if model:
        quiet(record, None)
