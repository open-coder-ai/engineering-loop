"""Read a Devin Local session export (one JSON object of tables) as run_trace rows; a shell exit is unknown."""
from run_trace_agents import (
    MAX_OPEN,
    call_part,
    decoded,
    document,
    failed_result,
    iso,
    row,
    shell_result,
    text_part,
)

NAME = "devin"
TABLES = ("session", "message_nodes", "tool_call_state")
SHELLS = ("exec", "shell", "execute", "bash")  # the sample ran no shell command, so no recorded exit field is known


def recognise(first, whole):
    """Return whether the document holds the Devin session tables."""
    found = whole if whole is not None else first
    return isinstance(found, dict) and all(isinstance(found.get(table), list) for table in TABLES)


def rows(path, deadline, skipped):
    """Yield (node id, row): nodes by node_id, a repeated message once; a call's status comes from tool_call_state."""
    doc = document(path, deadline) or {}
    status, kinds = {}, {}
    for state in (s for s in doc.get("tool_call_state") or [] if isinstance(s, dict)):
        update = decoded(state.get("tool_call_update_json"), deadline, skipped, f"{path}:tool_call_state")
        call = decoded(state.get("tool_call_json"), deadline, skipped, f"{path}:tool_call_state")
        if isinstance(update, dict) and isinstance(state.get("tool_call_id"), str) and len(status) < MAX_OPEN:
            status[state["tool_call_id"]] = update.get("status")
            kinds[state["tool_call_id"]] = call.get("kind") if isinstance(call, dict) else None
    nodes = [n for n in doc.get("message_nodes") or [] if isinstance(n, dict) and type(n.get("node_id")) is int]
    seen = set()
    for node in sorted(nodes, key=lambda n: n["node_id"])[:MAX_OPEN]:
        message = decoded(node.get("chat_message"), deadline, skipped, f"{path}:node {node['node_id']}")
        known = message.get("message_id") if isinstance(message, dict) else None
        if not isinstance(message, dict) or (known in seen if isinstance(known, (str, int)) else False):
            continue
        if isinstance(known, (str, int)):
            seen.add(known)
        stamp = iso(node.get("created_at"))
        if message.get("role") == "user":
            yield node["node_id"], row("user", stamp, [text_part(message.get("content"))])
        for call in (c for c in message.get("tool_calls") or [] if isinstance(c, dict)):
            yield from tool(node["node_id"], call, stamp, status, kinds)


def tool(position, call, stamp, status, kinds):
    """Yield the rows of one call: the call, and its result when its status is recorded."""
    call_id, name = call.get("id"), call.get("name")
    call_id = call_id if isinstance(call_id, (str, int)) else None  # a list or a mapping names no call
    given = call.get("arguments") if isinstance(call.get("arguments"), dict) else {}
    shell = name in SHELLS or kinds.get(call_id) == "execute"
    command = given.get("command") if isinstance(given.get("command"), str) else None
    path = given.get("file_path") or given.get("path")
    inside = {"command": command} if shell and command else {"path": path} if isinstance(path, str) else {}
    yield position, row("assistant", stamp, [call_part(call_id, name, inside)])
    if shell:
        yield position, row("user", stamp, [shell_result(call_id, command, None)])
    elif status.get(call_id) == "failed":
        yield position, row("user", stamp, [failed_result(call_id, "failed")])
