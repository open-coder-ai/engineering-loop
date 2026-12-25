"""What another client's hook says of a finished helper, as the Agent hook's input in Claude Code's form.

Copilot returns the helper's text in PostToolUse, under its own names. Codex starts a helper without waiting, so its
text comes in SubagentStop, and what it was asked stands only in the helper's own session file. The seal then checks
the call as it checks any other; what cannot be told for certain is given back as no call at all.
Sources: github/docs content/copilot/reference/hooks-reference.md; openai/codex codex-rs/hooks/schema/generated."""
import os
import re

import agent_identity
from run_log_reply import rows

UNKNOWN = "a helper of no known kind"
PLAIN = "default"  # Codex's helper with no role: what a call without a type gives
TASK = re.compile(r"Message Type: NEW_TASK\nTask name: [^\n]*\nSender: [^\n]*\nPayload:\n")
OWN_ROLE = re.compile(rf"(?m)^[ \t]*(?:\[[ \t]*)?agents[ \t]*\.[ \t]*[\"']?{PLAIN}\b")


def given(call, key):
    """Return a part of the hook's input as a dict, {} when it is none."""
    return call[key] if isinstance(call.get(key), dict) else {}


def from_copilot(call):
    """Return Copilot's PostToolUse input as Claude Code's: the helper's kind and its text under the names read here."""
    tool, result = given(call, "tool_input"), given(call, "tool_result")
    text = result.get("text_result_for_llm") if result.get("result_type") == "success" else ""
    return {**call, "tool_input": {**tool, "subagent_type": tool.get("agent_type") or UNKNOWN},
            "tool_response": {"content": text if isinstance(text, str) else ""}}


def asked_of(item):
    """Return the texts one response item of a helper's session file asks of it; None where one cannot be read."""
    content = item.get("content") if isinstance(item.get("content"), list) else [None]
    if item.get("type") not in ("agent_message", "message"):
        return []
    if not all(isinstance(part, dict) for part in content):
        return None
    if item.get("type") == "agent_message":
        text = "".join(str(part.get("text") or "") for part in content if part.get("type") == "input_text")
        plain = TASK.match(text) and all(part.get("type") == "input_text" for part in content)
        return [TASK.sub("", text, count=1)] if plain else None
    if item.get("role") != "user":
        return []
    kinds = given(item, "internal_chat_message_metadata_passthrough").get("content_item_kinds")
    if not isinstance(kinds, list) or len(kinds) != len(content):
        return None
    mine = [(kind, part) for kind, part in zip(kinds, content) if str(kind).startswith("user.")]
    return [part.get("text") for _, part in mine] if all(kind == "user.text" for kind, _ in mine) else None


def only_order(path, agent, session):
    """Return the one text a Codex helper was asked, from its session file; None when the file is not that helper's,
    it was not started by the session itself, it knows the session's history, or it was asked more than once."""
    found = rows(path)
    first = next(found, {})
    meta = given(first, "payload")
    source = given(given(meta, "source"), "subagent")
    if (first.get("type") != "session_meta" or not agent or meta.get("id") != agent or meta.get("forked_from_id")
            or given(source, "thread_spawn").get("parent_thread_id") != session):
        return None
    asked = []
    for row in found:
        if row.get("type") == "session_meta":  # another session's rows follow: a history taken over
            return None
        texts = asked_of(given(row, "payload")) if row.get("type") == "response_item" else []
        if texts is None or len(asked) + len(texts) > 1:
            return None
        asked += texts
    return asked[0] if asked and isinstance(asked[0], str) else None


def replaced(folder):
    """Say whether a role of the person's own may stand under the name of Codex's plain helper."""
    if agent_identity.defined(PLAIN, folder):
        return True
    for place in agent_identity.homes(folder, (".codex",)):
        path = os.path.join(place, "config.toml")
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                if OWN_ROLE.search(handle.read()):
                    return True
        except FileNotFoundError:
            continue
        except OSError:
            return True  # a file that cannot be read may name one
    return False


def from_codex(call):
    """Return Codex's SubagentStop input as the return of the call that started the helper, or None."""
    text, kind = call.get("last_assistant_message"), call.get("agent_type")
    prompt = only_order(call.get("agent_transcript_path"), call.get("agent_id"), call.get("session_id"))
    if call.get("hook_event_name") != "SubagentStop" or prompt is None or not isinstance(text, str):
        return None
    plain = kind == PLAIN and not replaced(call.get("cwd"))
    return {"tool_name": "Agent", "cwd": call.get("cwd"), "tool_response": {"content": text},
            "tool_input": {"prompt": prompt, "subagent_type": None if plain else kind or UNKNOWN}}


def as_claude(event, call, client=None):
    """Return (event, call) as Claude Code's hook gives them; its own input is given back untouched."""
    if client == "codex":
        found = from_codex(call) if event == ["stop"] else None
        return (["post"], found) if found else ([], {})
    if event == ["post"] and "tool_response" not in call and isinstance(call.get("tool_result"), dict):
        return event, from_copilot(call)
    return event, call
