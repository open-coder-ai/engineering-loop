"""Read a Codex rollout (JSONL) as run_trace rows; a command's exit is the CommandExecution item's exit_code."""
import json
import re

from run_trace_agents import (
    MAX_OPEN,
    call_part,
    dicts,
    row,
    shell_input,
    shell_result,
    text_part,
)
from run_trace_read import rows_of

NAME = "codex"
COMMAND = re.compile(r'cmd:\s*("(?:[^"\\]|\\.)*")')  # the string literal of tools.exec_command({cmd: "..."}); not run


def recognise(first, whole):
    """Return whether the first row is a Codex rollout's session_meta."""
    payload = (first or {}).get("payload")
    return (first or {}).get("type") == "session_meta" and isinstance(payload, dict) and "cli_version" in payload


def literal(source):
    """Return the command a `tools.exec_command` script names, read as a JSON string literal, or None."""
    found = COMMAND.search(source) if isinstance(source, str) else None
    try:
        text = json.loads(found.group(1)) if found else None
    except ValueError:
        return None
    return text if isinstance(text, str) else None


def rows(path, deadline, skipped):
    """Yield (line number, row): a call and its result together, once the call's output arrives."""
    open_calls, done = {}, []  # call_id -> [stamp, number, name, command]; CommandExecution items seen since the call
    for number, item in rows_of(path, deadline, skipped):
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        kind, stamp = payload.get("type"), item.get("timestamp")
        if item.get("type") == "event_msg" and kind == "item_completed" and isinstance(payload.get("item"), dict):
            if payload["item"].get("type") == "CommandExecution" and len(done) < MAX_OPEN:
                done.append(payload["item"])
        elif item.get("type") != "response_item":
            continue
        elif kind == "custom_tool_call" and isinstance(payload.get("call_id"), str) and len(open_calls) < MAX_OPEN:
            open_calls[payload["call_id"]] = [stamp, number, payload.get("name"), literal(payload.get("input"))]
            done.clear()
        elif kind == "custom_tool_call_output" and isinstance(payload.get("call_id"), str) \
                and payload["call_id"] in open_calls:
            yield from finish(payload["call_id"], open_calls.pop(payload["call_id"]), done, stamp)
            done.clear()
        elif kind == "message" and payload.get("role") == "user":
            parts = [text_part(p.get("text")) for p in dicts(payload.get("content"))]
            yield number, row("user", stamp, parts)
    for call_id, (stamp, number, name, command) in open_calls.items():
        yield number, row("assistant", stamp, [call_part(call_id, name, shell_input(command))])
        yield number, row("user", stamp, [shell_result(call_id, command, None)])


def finish(call_id, found, done, stamp):
    """Yield the rows of one finished call: its exit is known only when exactly one command ran and it matches."""
    start, number, name, command = found
    ran = done[0] if len(done) == 1 else None
    seen = ran.get("parsed_cmd") if ran else None
    seen = seen[0].get("cmd") if isinstance(seen, list) and seen and isinstance(seen[0], dict) else None
    if command is None:
        command = seen if isinstance(seen, str) else None
    recorded = ran.get("exit_code") if ran and (seen is None or seen == command) else None
    yield number, row("assistant", start, [call_part(call_id, name, shell_input(command))])
    yield number, row("user", stamp, [shell_result(call_id, command, recorded)])
