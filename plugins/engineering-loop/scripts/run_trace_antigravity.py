"""Read an Antigravity transcript (JSONL) as run_trace rows; the exit is the result's header line, never its output."""
import json
import re

from run_trace_agents import (
    MAX_OPEN,
    call_part,
    row,
    shell_input,
    shell_result,
    text_part,
)
from run_trace_read import rows_of

NAME = "antigravity"
EXIT = re.compile(r"Command exited with code (\d{1,9})\.")
TASK = re.compile(r"background task with task id: (\S{1,200})")
DONE = re.compile(r'^\[Message\][^\n]*content=Task id "([^"\n]{1,200})" finished with result:\n', re.MULTILINE)


def recognise(first, whole):
    """Return whether the first row is an Antigravity step."""
    return isinstance(first, dict) and "step_index" in first and first.get("source") in (
        "USER_EXPLICIT", "MODEL", "SYSTEM") and "type" in first


def header(text):
    """Return the exit code the result's header block (the lines before the first blank line) records, or None."""
    for line in text.split("\n\n", 1)[0].splitlines():
        found = EXIT.fullmatch(line.strip())
        if found:
            return int(found.group(1))
    return None


def argument(value):
    """Return a tool argument: a string, or the string a JSON-encoded string holds."""
    if isinstance(value, str):
        try:
            inner = json.loads(value)
        except ValueError:
            return value
        return inner if isinstance(inner, str) else value
    return None


def rows(path, deadline, skipped):
    """Yield (line number, row); a call's result is the next GENERIC step, in call order."""
    queue, tasks, number = [], {}, 0  # queue: [call_id, name, command, line]; tasks: task id -> that entry
    for number, step in rows_of(path, deadline, skipped):
        kind, stamp, content = step.get("type"), step.get("created_at"), step.get("content")
        if kind == "PLANNER_RESPONSE" and isinstance(step.get("tool_calls"), list):
            for index, call in enumerate(c for c in step["tool_calls"] if isinstance(c, dict)):
                args = call.get("args") if isinstance(call.get("args"), dict) else {}
                command = argument(args.get("CommandLine")) if call.get("name") == "run_command" else None
                path_ = argument(args.get("Path"))
                inside = shell_input(command) if command is not None else {"path": path_} if path_ else {}
                entry = [f"step{step.get('step_index')}-{index}", call.get("name"), command, number]
                if len(queue) < MAX_OPEN:
                    queue.append(entry)
                yield number, row("assistant", stamp, [call_part(entry[0], entry[1], inside)])
        elif kind == "GENERIC" and isinstance(content, str) and queue:
            entry = queue.pop(0)
            started = TASK.search(content.split("\n\n", 1)[0]) if step.get("status") == "RUNNING" else None
            if started and len(tasks) < MAX_OPEN:
                tasks[started.group(1)] = entry
            elif entry[2] is not None:
                yield number, row("user", stamp, [shell_result(entry[0], entry[2], header(content))])
        elif kind == "SYSTEM_MESSAGE" and isinstance(content, str):
            found = DONE.search(content)
            if found and found.group(1) in tasks:
                entry = tasks.pop(found.group(1))
                result = content[found.end():]
                yield number, row("user", stamp, [shell_result(entry[0], entry[2], header(result))])
        elif kind == "USER_INPUT":
            yield number, row("user", stamp, [text_part(content)])
    for entry in list(tasks.values()) + [e for e in queue if e[2] is not None]:
        yield entry[3], row("user", None, [shell_result(entry[0], entry[2], None)])
