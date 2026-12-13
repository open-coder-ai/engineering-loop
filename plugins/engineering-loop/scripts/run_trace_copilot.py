"""Read a Copilot agent session (events.jsonl) as run_trace rows; the exit is shellExecution.exitCode."""
from run_trace_agents import (
    MAX_OPEN,
    call_part,
    row,
    shell_input,
    shell_result,
    text_part,
)
from run_trace_read import rows_of

NAME = "copilot"
SHELLS = ("powershell", "bash", "shell", "zsh", "sh")


def recognise(first, whole):
    """Return whether the first row is a Copilot agent session.start."""
    data = (first or {}).get("data")
    return (first or {}).get("type") == "session.start" and isinstance(data, dict) and "sessionId" in data


def rows(path, deadline, skipped):
    """Yield (line number, row); a call starts at tool.execution_start and ends at tool.execution_complete."""
    open_calls = {}  # toolCallId -> [name, command]
    for number, event in rows_of(path, deadline, skipped):
        data, stamp = event.get("data"), event.get("timestamp")
        if not isinstance(data, dict):
            continue
        call_id = data.get("toolCallId")
        if event.get("type") == "user.message":
            yield number, row("user", stamp, [text_part(data.get("content"))])
        elif event.get("type") == "tool.execution_start" and isinstance(call_id, str):
            args = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
            name = data.get("toolName")
            command = args.get("command") if name in SHELLS else None
            if len(open_calls) < MAX_OPEN:
                open_calls[call_id] = (name, command)
            inside = shell_input(command) if name in SHELLS else {"path": args["path"]} if isinstance(
                args.get("path"), str) else {}
            yield number, row("assistant", stamp, [call_part(call_id, name, inside)])
        elif event.get("type") == "tool.execution_complete" and isinstance(call_id, str) and call_id in open_calls:
            name, command = open_calls.pop(call_id)
            if name in SHELLS:
                shell = data.get("shellExecution")
                recorded = shell.get("exitCode") if isinstance(shell, dict) else None
                yield number, row("user", stamp, [shell_result(call_id, command, recorded, guarded=True)])
    for call_id, (name, command) in open_calls.items():
        if name in SHELLS:
            yield 0, row("user", None, [shell_result(call_id, command, None)])
