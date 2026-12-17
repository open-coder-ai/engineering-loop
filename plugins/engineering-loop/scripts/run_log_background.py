"""Close a background agent's start in the run log from its completion notice in the session transcript."""
import html
import json
import os
import re

NOTICE = re.compile(r"<task-notification>(.*?)</task-notification>", re.DOTALL)
AGENT_ID = re.compile(r"agent[_ ]?id[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_-]+)", re.IGNORECASE)
CLOSED = "background-closed.json"
CALLS = ("Agent", "Task")


def tag(text, name):
    """Return the text of the first <name> element in a notice, or ''."""
    found = re.search(rf"<{name}>\s*(.*?)\s*</{name}>", text, re.DOTALL)
    return found.group(1) if found else ""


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


def blocks(line):
    """Return the content blocks of a transcript line."""
    message = line.get("message") if isinstance(line.get("message"), dict) else {}
    content = message.get("content")
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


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


def harness_notices(line):
    """Return (text, usage dict) for a line the harness wrote as a task notice, else None. Two shapes only: a queued
    command attachment (mid-turn) and a user turn marked with the notice origin (lead idle). Both carry a mark only the
    harness sets, so a notice quoted in a reply or a tool result is never one."""
    attachment = line.get("attachment") if isinstance(line.get("attachment"), dict) else {}
    if line.get("type") == "attachment" and attachment.get("type") == "queued_command":
        origin = attachment.get("origin") if isinstance(attachment.get("origin"), dict) else {}
        if "task-notification" in (attachment.get("commandMode"), origin.get("kind")):
            usage = attachment.get("usage") if isinstance(attachment.get("usage"), dict) else {}
            return (attachment.get("prompt") if isinstance(attachment.get("prompt"), str) else ""), usage
    origin = line.get("origin") if isinstance(line.get("origin"), dict) else {}
    if line.get("type") == "user" and origin.get("kind") == "task-notification":
        message = line.get("message") if isinstance(line.get("message"), dict) else {}
        content = message.get("content")
        if isinstance(content, list):
            content = " ".join(block["text"] for block in blocks(line)
                               if block.get("type") == "text" and isinstance(block.get("text"), str))
        return (content if isinstance(content, str) else ""), {}
    return None


def count(*values):
    """Return the first value that is a whole non-negative number, or a digit string as a number, else None."""
    for value in values:
        if type(value) is int and value >= 0:
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    return None


def notices(lines):
    """Return one dict (task, use, status, tokens, ms) for each harness completion notice in the transcript; only the
    first notice of a line counts. The tokens are the usage the line carries, else the notice's subagent_tokens."""
    found = []
    for line in lines:
        said = harness_notices(line)
        body = NOTICE.search(html.unescape(said[0])) if said else None
        if body is None:
            continue
        usage, text = said[1], body.group(1)
        found.append({"task": tag(text, "task-id"), "use": tag(text, "tool-use-id"),
                      "status": tag(text, "status").lower() or "completed",
                      "trusted": count(usage.get("totalTokens")) is not None,  # the harness's own count, not the text's
                      "tokens": count(usage.get("totalTokens"), tag(text, "subagent_tokens"),
                                      tag(text, "total_tokens")),
                      "ms": count(usage.get("durationMs"), tag(text, "duration_ms"))})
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
            if not spec or not matches(use_id, launch, notice) or not os.path.isdir(spec) or use_id in closed_ids(spec):
                continue
            with budget.budget_lock(spec, "background.lock"):
                if use_id in closed_ids(spec):
                    continue
                args = make({"tool_input": {"model": launch["model"]}}, launch["fields"])
                args.tokens, args.tokens_trusted = notice["tokens"], notice["trusted"]
                label = f"[{args.stage}] {args.agent.removesuffix('-agent')}"
                if not record.open_runs(log.load_or_empty(spec)).get((args.stage, args.agent)):
                    mark_closed(spec, use_id)  # recorded by hand or by save-findings already
                    continue
                if notice["status"] in ("completed", "complete", "success", "succeeded"):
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


def close_finished(call, hook):
    """Close the starts of background agents whose completion notice is in the session transcript, as the hook module
    `hook` records a foreground return; return the lines to print. A fault is one line, and nothing else changes."""
    import collect_run_summary_log as log
    path = call.get("transcript_path")
    if not isinstance(path, str) or not path:
        return []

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
        return sweep(lines, hook.run_log_line, hook.arguments, give_back, cancel) if lines else []
    except BaseException as error:  # noqa: BLE001  a fault here must not stop the call
        return [f"run-log: background returns not recorded ({type(error).__name__})"]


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
