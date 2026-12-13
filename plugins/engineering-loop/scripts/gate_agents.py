"""The gate as a pre-tool hook in other agents: read each agent's hook input as Claude Code's, print its own refusal.

Claude Code is the default (no agent named): its input and its refusal are untouched. The other agents are named by
`loop_gate.py hook --agent NAME`; the sources of each shape are in hooks/AGENTS-HOOKS.md.
"""
import json
import re

AGENTS = ("claude", "copilot", "cursor", "codex", "droid", "gemini", "kimi", "opencode")
STATE = {"agent": None, "denied": False}

# each agent's tool names for the three kinds the gate judges: a shell command and a file write or edit
TOOLS = {
    "copilot": {"bash": "Bash", "powershell": "PowerShell", "create": "Write", "edit": "Edit",
                "str_replace_editor": "Edit", "apply_patch": "Edit"},
    "cursor": {"Shell": "Bash", "Write": "Write", "StrReplace": "Edit", "Edit": "Edit"},
    "codex": {"Bash": "Bash", "apply_patch": "Edit"},
    "droid": {"Execute": "Bash", "Create": "Write", "Edit": "Edit", "ApplyPatch": "Edit", "MultiEdit": "MultiEdit"},
    "gemini": {"run_shell_command": "Bash", "write_file": "Write", "replace": "Edit"},
    "kimi": {"Shell": "Bash", "WriteFile": "Write", "StrReplaceFile": "Edit"},
    "opencode": {"bash": "Bash", "write": "Write", "edit": "Edit", "multiedit": "MultiEdit"},
}
PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$", re.MULTILINE)


def named(agent):
    """Return True when an agent other than Claude Code is being served."""
    return agent not in (None, "claude")


def refusal(agent, reason):
    """Return the JSON text that agent reads as a refusal of the tool call."""
    if agent in ("copilot", "opencode"):
        shape = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    elif agent == "cursor":
        shape = {"permission": "deny", "user_message": reason, "agent_message": reason}
    elif agent == "gemini":
        shape = {"decision": "deny", "reason": reason}
    else:  # codex, droid and kimi read the nested form only; Codex's schema allows no other top-level key
        decision = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
        shape = {"hookSpecificOutput": decision}
    return json.dumps(shape)


def objectof(value):
    """Return a tool's input as an object: JSON text is decoded; anything else that is no object is refused."""
    value = json.loads(value) if isinstance(value, str) else value
    if not isinstance(value, dict):
        raise TypeError("the tool input is not an object")
    return value


def patch_paths(patch):
    """Return the files a Codex apply_patch text adds, updates, deletes or moves to."""
    if not isinstance(patch, str):
        raise TypeError("the patch is not text")
    return PATCH_FILE.findall(patch)


def one(agent, tool, given, cwd, session):
    """Return one tool call as Claude Code's hook input."""
    if not isinstance(tool, str):
        raise TypeError("the tool name is not text")
    found = TOOLS[agent].get(tool, tool)
    given = objectof(given)
    if agent == "codex" and tool == "apply_patch":
        given = {"paths": patch_paths(given.get("command"))}
    return {"tool_name": found, "tool_input": given, "cwd": cwd, "session_id": session}


def calls(agent, payload):
    """Return the tool calls in one hook input as Claude Code's hook inputs; raise when the input cannot be read."""
    if not named(agent):
        return [payload]
    if not isinstance(payload, dict):
        raise TypeError("the hook input is not an object")
    cwd = payload.get("cwd")
    if cwd is None and isinstance(payload.get("workspace_roots"), list) and payload["workspace_roots"]:
        cwd = payload["workspace_roots"][0]
    session = payload.get("session_id") or payload.get("sessionId") or payload.get("conversation_id")
    if agent == "copilot" and "toolCalls" in payload:  # the VS Code agent host: a list of calls (measured)
        found = payload["toolCalls"]
        if not isinstance(found, list) or not found:
            raise TypeError("the tool calls are not a list")
        return [one(agent, call["name"], call["args"], cwd, session) for call in found]
    if agent == "copilot" and "toolName" in payload:  # the CLI's camelCase form
        return [one(agent, payload["toolName"], payload.get("toolArgs", {}), cwd, session)]
    if agent == "opencode":  # the plugin sends the tool's name and the arguments the tool will run with
        return [one(agent, payload["tool"], payload["args"], cwd, session)]
    return [one(agent, payload["tool_name"], payload["tool_input"], cwd, session)]
