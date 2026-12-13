"""Read a Cursor agent transcript (JSONL) as run_trace rows; it records no result, so every shell exit is unknown."""
from run_trace_agents import call_part, dicts, row, shell_result, text_part
from run_trace_read import rows_of

NAME = "cursor"
SHELLS = ("Shell",)


def recognise(first, whole):
    """Return whether the first row is a Cursor transcript line: a role and a message of content items, no type."""
    message = (first or {}).get("message")
    return (first or {}).get("role") in ("user", "assistant") and "type" not in first and isinstance(
        message, dict) and isinstance(message.get("content"), list)


def rows(path, deadline, skipped):
    """Yield (line number, row); a tool_use has no id and no result, so each shell call gets an unknown exit."""
    for number, line in rows_of(path, deadline, skipped):
        message = line.get("message") if isinstance(line.get("message"), dict) else {}
        items = dicts(message.get("content"))
        if line.get("role") == "user":
            texts = [text_part(item.get("text")) for item in items if item.get("type") == "text"]
            yield number, row("user", None, texts)
        elif line.get("role") == "assistant":
            calls = [(f"line{number}-{index}", item) for index, item in enumerate(
                item for item in items if item.get("type") == "tool_use")]
            parts = [call_part(call_id, item.get("name"), item.get("input") if isinstance(item.get("input"), dict)
                               else {}) for call_id, item in calls]
            yield number, row("assistant", None, parts)
            results = [shell_result(call_id, (item.get("input") or {}).get("command") if isinstance(
                item.get("input"), dict) else None, None) for call_id, item in calls if item.get("name") in SHELLS]
            if results:
                yield number, row("user", None, results)
