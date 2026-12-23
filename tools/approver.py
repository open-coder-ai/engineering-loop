"""A logged test approver: answers Claude Code's permission prompts in a THROWAWAY test container, for a person.

Run as the MCP server behind `claude -p --permission-prompt-tool mcp__<server>__approve`. It never belongs in a
settings file a real user loads. Usage: approver.py --test-root DIR --repo OWNER/NAME [--repo ...] [--log FILE]
Every request is one line in the JSONL log (secret-looking values redacted); it refuses to start without a test root
and a repository list. See tools/README.md.
"""
import argparse
import json
import re
import sys

import approver_log
from approver_paths import Config, StartError, credential_problem
from approver_shell import judge_command

ALLOWED_TOOLS = ("Bash", "Monitor", "Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "NotebookEdit")
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}


def decide(tool, tool_input, cfg):
    """Return (allow, rule, reason) for one permission request."""
    if not isinstance(tool, str) or not tool or not isinstance(tool_input, dict):
        return False, "bad-request", "the request names no tool or has no input object"
    cfg.base, cfg.track_cd = cfg.workdir, False  # every request starts where the session started
    if tool not in ALLOWED_TOOLS:
        return False, "tool-not-allowed", f"{tool} is not on the short list this approver answers for"
    try:
        problem = judge(tool, tool_input, cfg)
    except Exception as error:  # fail closed: a request the approver cannot judge is refused
        return False, "internal-error", f"{type(error).__name__}: {error}"
    return (False, *problem) if problem else (True, "default-allow", "nothing in this request is on the refusal list")


def text_of(tool_input, key):
    """Return a string field of the input, or None when it is missing or not text."""
    value = tool_input.get(key)
    return value if isinstance(value, str) and value else None


def judge(tool, tool_input, cfg):
    """Return a (rule, why) refusal for the request, or None."""
    if tool in ("Bash", "Monitor"):  # Monitor runs a shell command in the background: judged exactly like Bash
        command = tool_input.get("command")
        if not isinstance(command, str):
            return "bad-request", f"{tool} has no command text"
        return judge_command(command, cfg)
    if tool in WRITE_TOOLS:
        path = text_of(tool_input, WRITE_TOOLS[tool])
        if not path:
            return "bad-request", f"{tool} names no path"
        why = cfg.search_problem(path) or credential_problem(path)
        if why:
            return "credentials", why
        why = cfg.writable(path)
        return ("write-outside-root", f"{tool}: {why}") if why else None
    if tool == "Read":
        path = text_of(tool_input, "file_path")
        if not path:
            return "bad-request", "Read names no file"
        why = cfg.search_problem(path)
        return ("credentials", why) if why else None
    for key in ("path", "pattern", "glob"):  # Glob and Grep: the folder, and the part of a pattern before a glob
        value = tool_input.get(key)
        if value is not None and not isinstance(value, str):
            return "bad-request", f"{tool} {key} is not text"
        if value and (key == "path" or value.startswith(("/", "~"))):
            literal = re.split(r"[*?\[{]", value, 1)[0] or "."
            why = cfg.search_problem(literal)
            if why:
                return "credentials", why
    return None


def reply(allow, rule, reason, tool_input):
    """Return the JSON text Claude Code expects back from a permission prompt tool."""
    if allow:
        return json.dumps({"behavior": "allow", "updatedInput": tool_input})
    return json.dumps({"behavior": "deny", "message": f"test approver refused ({rule}): {reason}"})


def handle(arguments, cfg):
    """Judge one tools/call, log it, and return the reply text."""
    arguments = arguments if isinstance(arguments, dict) else {}
    tool, tool_input = arguments.get("tool_name"), arguments.get("input")
    allow, rule, reason = decide(tool, tool_input, cfg)
    entry = approver_log.record(tool, tool_input if isinstance(tool_input, dict) else {}, arguments.get("tool_use_id"),
                                "allow" if allow else "deny", rule, reason)
    approver_log.append(cfg.log_path, entry)
    return reply(allow, rule, reason, tool_input if allow else {})


SCHEMA = {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                                           "tool_use_id": {"type": "string"}}, "required": ["tool_name", "input"]}


def respond(message, cfg):
    """Return the JSON-RPC response to one message, or None for a notification."""
    method, ident = message.get("method"), message.get("id")
    if ident is None:
        return None
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion", "2024-11-05")
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "test-approver", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [{"name": "approve", "description": "Answer a permission prompt in a throwaway test "
                             "container; every request is logged.", "inputSchema": SCHEMA}]}
    elif method == "tools/call" and (not isinstance(message.get("params"), dict)
                                     or message["params"].get("name") in ("approve", None)):
        params = message.get("params")
        try:
            text = handle(params.get("arguments") if isinstance(params, dict) else None, cfg)
        except Exception as error:  # a request that cannot be judged or logged is an explicit deny, never an error
            text = reply(False, "internal-error", f"{type(error).__name__}: {error}", {})
        result = {"content": [{"type": "text", "text": text}]}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"unknown request {method}"}}
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def serve(cfg, lines=sys.stdin, out=sys.stdout):
    """Answer JSON-RPC messages, one per line, until the input ends."""
    for line in lines:
        if not line.strip():
            continue
        try:
            answer = respond(json.loads(line), cfg)
        except (ValueError, AttributeError):
            answer = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "not a JSON-RPC message"}}
        if answer is not None:
            out.write(json.dumps(answer) + "\n")
            out.flush()


def main(argv=None):
    """Start the server; exit 2 without a usable test root and repository list."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--test-root", help="the folder the test may write in (required)")
    parser.add_argument("--repo", action="append", help="owner/name the test may touch; repeat or comma-separate")
    parser.add_argument("--log", help="JSONL log, outside the test root (default: beside it)")
    parser.add_argument("--workdir", help="the folder the session starts in, inside the test root (default: this "
                        "process's own folder, which Claude Code sets to the session's)")
    args = parser.parse_args(argv)
    if sys.platform == "win32":  # fail closed: its path and credential rules read POSIX paths
        sys.stderr.write("approver: refusing to start: it reads POSIX paths, so on native Windows it would allow "
                         "what it must refuse\n")
        return 2
    try:
        cfg = Config(args.test_root, args.repo, args.log, args.workdir)
    except StartError as error:
        sys.stderr.write(f"approver: refusing to start: {error}\n")
        return 2
    sys.stderr.write(f"approver: THROWAWAY TEST CONTAINERS ONLY. root {cfg.root}; repos {sorted(cfg.repos)}; "
                     f"log {cfg.log_path}\n")
    serve(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
