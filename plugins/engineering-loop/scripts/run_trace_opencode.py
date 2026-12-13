"""Read an OpenCode session export (one JSON object of tables) as run_trace rows; the exit is state.metadata.exit."""
from run_trace_agents import (
    MAX_OPEN,
    call_part,
    decoded,
    dicts,
    document,
    iso,
    row,
    shell_input,
    shell_result,
    text_part,
)

NAME = "opencode"
TABLES = ("session_v2", "session_message", "session_part")


def recognise(first, whole):
    """Return whether the document holds the OpenCode session tables."""
    found = whole if whole is not None else first
    return isinstance(found, dict) and all(isinstance(found.get(table), list) for table in TABLES)


def seconds(value):
    """Return a millisecond epoch as seconds, or None."""
    return value / 1000 if type(value) in (int, float) else None


def rows(path, deadline, skipped):
    """Yield (position, row): messages by seq, their parts by ordinal; a tool part holds the call and its result."""
    doc = document(path, deadline) or {}
    messages = dicts(doc.get("session_message"))
    parts = {}
    for part in dicts(doc.get("session_part")):
        if isinstance(part.get("message_id"), str):
            parts.setdefault(part["message_id"], []).append(part)
    ordered = sorted(messages, key=lambda m: m.get("seq") if type(m.get("seq")) is int else 0)
    for position, message in enumerate(ordered[:MAX_OPEN], 1):
        where = f"{path}:message {position}"
        if message.get("type") == "user":
            data = decoded(message.get("data"), deadline, skipped, where) or {}
            meta = data.get("metadata") if isinstance(data, dict) and isinstance(data.get("metadata"), dict) else {}
            yield position, row("user", iso(seconds(message.get("time_created"))), [text_part(meta.get("displayText"))])
        for part in sorted(parts.get(str(message.get("id")), [])[:MAX_OPEN],
                           key=lambda p: p.get("ordinal") if type(p.get("ordinal")) is int else 0):
            if part.get("type") != "tool" or not isinstance(part.get("call_id"), str):
                continue
            data = decoded(part.get("data"), deadline, skipped, f"{where} part {part.get('ordinal')}")
            if isinstance(data, dict):
                yield from tool(position, part, data)


def tool(position, part, data):
    """Yield the call row and, for a shell call, the result row of one tool part."""
    state = data.get("state") if isinstance(data.get("state"), dict) else {}
    given = state.get("input") if isinstance(state.get("input"), dict) else {}
    name, call_id, stamp = data.get("name"), part["call_id"], iso(seconds(part.get("time_created")))
    if name == "shell":
        command = given.get("command") if isinstance(given.get("command"), str) else None
        meta = state.get("metadata") if isinstance(state.get("metadata"), dict) else {}
        yield position, row("assistant", stamp, [call_part(call_id, name, shell_input(command))])
        yield position, row("user", iso(seconds(part.get("time_updated"))),
                            [shell_result(call_id, command, meta.get("exit"))])
    else:
        inside = {"path": given["path"]} if isinstance(given.get("path"), str) else {}
        yield position, row("assistant", stamp, [call_part(call_id, name, inside)])
