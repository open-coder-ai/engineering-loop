"""The gate as a pre-tool hook in other agents: read each agent's hook input as Claude Code's, print its own refusal.

Claude Code is the default (no agent named): its input and its refusal are untouched. The other agents are named by
`loop_gate.py hook --agent NAME`; the sources of each shape are in hooks/AGENTS-HOOKS.md.
"""
import json
import os
import re

AGENTS = ("claude", "copilot", "cursor", "codex", "droid", "gemini", "kimi", "opencode")
STATE = {"agent": None, "denied": False}

# each agent's tool names for the three kinds the gate judges: a shell command and a file write or edit
TOOLS = {
    "copilot": {"bash": "Bash", "powershell": "PowerShell", "create": "Write", "edit": "Edit",
                "str_replace_editor": "Edit", "apply_patch": "Edit"},
    "cursor": {"Shell": "Bash", "Write": "Write", "StrReplace": "Edit", "Edit": "Edit", "ApplyPatch": "Edit",
               "Delete": "Write", "EditNotebook": "NotebookEdit"},
    "codex": {"Bash": "Bash", "apply_patch": "Edit"},
    "droid": {"Execute": "Bash", "Create": "Write", "Edit": "Edit", "ApplyPatch": "Edit", "MultiEdit": "MultiEdit"},
    "gemini": {"run_shell_command": "Bash", "write_file": "Write", "replace": "Edit"},
    "kimi": {"Shell": "Bash", "WriteFile": "Write", "StrReplaceFile": "Edit"},
    "opencode": {"bash": "Bash", "write": "Write", "edit": "Edit", "multiedit": "MultiEdit", "patch": "Edit",
                 "apply_patch": "Edit"},
}
# one reader for every patch text: the apply_patch form (*** Add/Update/Delete File:, *** Move to:) and a unified diff
PATCH_FILE = re.compile(r"^[ \t]*\*\*\* (?:Add File|Update File|Delete File|Move to):[ \t]*(.+?)\s*$", re.MULTILINE)
DIFF_FILE = re.compile(r"^[ \t]*(?:\+\+\+|---) (?:[ab]/)?(.+?)(?:\t.*)?\s*$", re.MULTILINE)
GIT_DIFF_FILE = re.compile(r"^[ \t]*diff --git (?:\"?a/(.+?)\"?) (?:\"?b/(.+?)\"?)\s*$", re.MULTILINE)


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


def unquoted(path):
    """Return a patch path without the quotes that wrap it."""
    path = path.strip()
    return path[1:-1] if len(path) > 1 and path[0] == path[-1] and path[0] in "\"'" else path


def patch_paths(patch):
    """Return the files a patch text adds, updates, deletes, moves to or (as a unified diff) changes."""
    if not isinstance(patch, str):
        raise TypeError("the patch is not text")
    found = PATCH_FILE.findall(patch) + DIFF_FILE.findall(patch)
    found += [name for pair in GIT_DIFF_FILE.findall(patch) for name in pair]
    return list(dict.fromkeys(name for name in map(unquoted, found) if name and name != "/dev/null"))


def texts(value):
    """Return every text a tool input holds, however deep (a patch may sit under any key)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in texts(item)]
    return []


def shell_patch_paths(command):
    """Return the files a patch given to a shell command names (apply_patch, a heredoc or an argument); [] when the
    command does not name apply_patch. The files are judged as a file-tool write is."""
    if not isinstance(command, str) or "apply_patch" not in command:
        return []
    return patch_paths(command)


FOLDER_KEYS = ("dir_path", "workdir")  # Gemini's run_shell_command and OpenCode's (and Codex's) shell: where it runs


def folder_of(given, cwd):
    """Return the folder a shell call names for where it runs, read against the session folder; cwd when it names none.

    A value that is not text, or a relative one with no session folder to read it against, cannot be read: TypeError.
    """
    named = [(key, given[key]) for key in FOLDER_KEYS if key in given and given[key] is not None]
    if not named:
        return cwd
    for key, value in named:
        if not isinstance(value, str):
            raise TypeError(f"{key} is not text")
    value = named[0][1]
    if not value.strip():
        return cwd
    value = os.path.expanduser(value)
    if os.path.isabs(value):
        return value
    if not isinstance(cwd, str) or not cwd:
        raise TypeError(f"{named[0][0]} is relative and the session folder is unknown")
    return os.path.join(cwd, value)


def one(agent, tool, given, cwd, session):
    """Return one tool call as Claude Code's hook input."""
    if not isinstance(tool, str):
        raise TypeError("the tool name is not text")
    found = TOOLS[agent].get(tool, tool)
    given = objectof(given)
    if found == "Bash":
        cwd = folder_of(given, cwd)
    if "patch" in tool.lower() and found != "Bash":  # any agent's patch tool, whatever key holds the patch text
        if not texts(given):
            raise TypeError("the patch is not text")
        found, given = "Edit", {"paths": [name for text in texts(given) for name in patch_paths(text)]}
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
