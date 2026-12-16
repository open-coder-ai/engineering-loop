"""Close a background agent's start in the run log from its completion notice in the session transcript."""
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
                said = AGENT_ID.search(" ".join(strings(block.get("content"))))
                if said:
                    found[block["tool_use_id"]]["agent_id"] = said.group(1)
    return found


def user_texts(line):
    """Return the texts a person-side (user) turn carries as its own words: a string content, or text blocks. A tool
    result is not one: an agent's reply is data, and a notice inside it is never a completion."""
    message = line.get("message") if isinstance(line.get("message"), dict) else {}
    content = message.get("content")
    if line.get("type") != "user" or not message:
        return []
    if isinstance(content, str):
        return [content]
    return [block["text"] for block in blocks(line)
            if block.get("type") == "text" and isinstance(block.get("text"), str)]


def notices(lines):
    """Return one dict (task, use, status, tokens, ms) for each completion notice in the transcript: a user turn
    that begins with the notice, and only its first notice, so a reply that quotes one closes nothing."""
    found = []
    for line in lines:
        for text in user_texts(line):
            body = NOTICE.match(text.lstrip())
            if body is None:
                continue
            number = {name: tag(body.group(1), name) for name in ("total_tokens", "duration_ms")}
            found.append({"task": tag(body.group(1), "task-id"), "use": tag(body.group(1), "tool-use-id"),
                          "status": tag(body.group(1), "status").lower() or "completed",
                          "tokens": int(number["total_tokens"]) if number["total_tokens"].isdigit() else None,
                          "ms": int(number["duration_ms"]) if number["duration_ms"].isdigit() else None})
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
                args.tokens = notice["tokens"]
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
