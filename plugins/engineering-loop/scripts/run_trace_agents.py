"""Pick the reader for a transcript of another coding agent and build the rows run_trace consumes (read-only)."""
import datetime
import json
import os
import re
import time

from run_trace_read import MAX_LINE, MAX_SECONDS, Cannot, open_regular
from run_trace_text import clean

MAX_DOC = 64 << 20  # bytes of a whole-document transcript (OpenCode, Devin) that are read
MAX_OPEN = 100000  # calls waiting for their result in one reader; past it a call is reported with its exit unknown
MAX_CODE = 1 << 32
# The one form that makes a compound command's recorded exit trustworthy: each statement stops the command at its
# first failure (witnessed in a Copilot session, whose recorded exit then is the first failing statement's).
GUARD = re.compile(r";\s*if \(\$LASTEXITCODE -ne 0\) \{ exit \$LASTEXITCODE \};?")


class Result(dict):
    """A tool result a reader built (never one read from a file): the only kind that may carry an exit note."""

    unknown = False


def exit_of(command, recorded, guarded=False):
    """Return the recorded exit code, or None (unknown) when none was recorded or a `;` command recorded 0.

    The code comes only from the field the caller read, never from output text. A command that holds a `;` runs
    several statements, and a recorded 0 may be the last one's, so it is unknown; a non-zero code is kept, and so is a
    zero when every `;` is the guard above (guarded=True, Copilot only).
    """
    if type(recorded) is not int or not -MAX_CODE < recorded < MAX_CODE:
        return None
    if recorded == 0:
        text = GUARD.sub(" ", command) if guarded and isinstance(command, str) else command
        if not isinstance(text, str) or ";" in text or "\n" in text:
            return None
    return recorded


def shell_result(call_id, command, recorded, guarded=False):
    """Return the tool_result part of a shell call: `exit N` (an error when N is not 0) or `exit unknown`."""
    code = exit_of(command, recorded, guarded)
    part = Result(type="tool_result", tool_use_id=call_id, is_error=code not in (None, 0),
                  content="exit unknown" if code is None else f"exit {code}")
    part.unknown = code is None
    return part


def failed_result(call_id, status):
    """Return the tool_result part of a call whose recorded status says it failed."""
    return Result(type="tool_result", tool_use_id=call_id, is_error=True, content=str(status)[:40])


def call_part(call_id, name, tool_input):
    """Return a tool_use part."""
    return {"type": "tool_use", "id": call_id, "name": name if isinstance(name, str) else "?", "input": tool_input}


def text_part(text):
    """Return a text part, or None when there is no text."""
    return {"type": "text", "text": text} if isinstance(text, str) and text else None


def row(kind, stamp, parts):
    """Return a row in the shape run_trace reads: its type, its timestamp text and its content parts."""
    return {"type": kind, "timestamp": stamp, "message": {"content": [part for part in parts if part]}}


def iso(seconds):
    """Return seconds since the epoch as an ISO timestamp, or None."""
    if type(seconds) not in (int, float):
        return None
    try:
        return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def dicts(value):
    """Return the objects in a list field, or [] when the field is not a list."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def shell_input(command):
    """Return the tool input of a shell call."""
    return {"command": command} if isinstance(command, str) else {}


def decoded(text, deadline, skipped, where):
    """Return the JSON value inside a string field, or None (noted in skipped) when it is not JSON."""
    if not isinstance(text, str) or len(text) > MAX_LINE:
        skipped.append(f"{where}: a field is not read (not text, or over {MAX_LINE >> 20} MB)")
        return None
    if time.monotonic() > deadline:
        raise Cannot(f"{where} was not read in {MAX_SECONDS} s")
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        skipped.append(f"{where}: a field is not JSON")
        return None


def document(path, deadline):
    """Return the JSON object a whole-document transcript holds, or None when the file is not one."""
    with open_regular_file(path) as handle:
        data = handle.read(MAX_DOC + 1)
    if len(data) > MAX_DOC:
        raise Cannot(f"{path} is over {MAX_DOC >> 20} MB")
    if time.monotonic() > deadline:
        raise Cannot(f"{path} was not read in {MAX_SECONDS} s")
    try:
        found = json.loads(data)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def open_regular_file(path):
    """Return the file as an open binary handle, not a link and not a device."""
    return os.fdopen(open_regular(path), "rb")


def first_row(path):
    """Return the first non-empty line of the file as a JSON object, or None."""
    with open_regular_file(path) as handle:
        for _ in range(8):
            line = handle.readline(MAX_LINE + 1)
            if not line:
                return None
            if line.strip():
                try:
                    found = json.loads(line) if len(line) <= MAX_LINE else None
                except (ValueError, RecursionError):
                    return None
                return found if isinstance(found, dict) else None
    return None


class ClaudeCode:
    """The format run_trace already reads; its rows come from the default reader, so `rows` is None."""

    NAME = "claude"
    rows = None
    TYPES = ("user", "assistant", "system", "summary", "file-history-snapshot", "queue-operation", "attachment",
             "derived-from")  # real transcripts open with an attachment or a derived-from row

    @staticmethod
    def recognise(first, whole):
        """Return whether the first row is a Claude Code row."""
        return (first or {}).get("type") in ClaudeCode.TYPES and any(
            key in first for key in ("sessionId", "uuid", "message", "leafUuid"))


def readers():
    """Return the reader modules, each with NAME, recognise(first, whole) and rows(path, deadline, skipped)."""
    import run_trace_antigravity
    import run_trace_codex
    import run_trace_copilot
    import run_trace_cursor
    import run_trace_devin
    import run_trace_opencode
    return [ClaudeCode, run_trace_codex, run_trace_antigravity, run_trace_copilot, run_trace_opencode,
            run_trace_devin, run_trace_cursor]


def reader_of(path, deadline):
    """Return the reader for a file, judged from its first row (or its whole document), or raise Cannot."""
    first, found = first_row(path), None
    modules = readers()
    whole = None
    if first is None or not any(module.recognise(first, None) for module in modules):
        whole = document(path, deadline)
    for module in modules:
        if module.recognise(first, whole):
            found = module
            break
    if found is None:
        raise Cannot(f"{clean(path, 200)}: not a transcript format run_trace reads")
    return found
