"""Save what a read-only agent of a quick run reports, in either form a client returns it."""
import hashlib
import json
import os
import re

from run_log_background import AGENT_ID, launched_in_background
from run_log_notice import blocks

REPLIES = ("critic-agent", "reviewer-agent", "security-reviewer-agent", "close-security-reviewer-agent",
           "reader-agent")
# the client's words in place of a report it delivered as a message (auto mode, Claude Code 2.1.271 and later)
NOTICE = re.compile(r"report was delivered to you as a message\b.*\bSubagentHandback\b", re.DOTALL)
NO_REPORT = ("run-log: reply not saved, this client delivered the report in a form this hook does not read; ask the "
             "same agent for it again")
SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def text_of(content):
    """Return the text of a tool response's content: a plain string, or its text blocks joined."""
    if isinstance(content, str):
        return content.strip()
    parts = content if isinstance(content, list) else []
    return "\n".join(block["text"] for block in parts
                     if isinstance(block, dict) and isinstance(block.get("text"), str)).strip()


def agent_transcript(path, agent_id):
    """Return where a sub-agent's transcript lies for the session transcript `path`, or None when not to be told."""
    if not isinstance(path, str) or not isinstance(agent_id, str) or not SAFE_ID.fullmatch(agent_id):
        return None
    name = f"agent-{agent_id}.jsonl"
    if os.path.basename(path) == name:
        return path
    return os.path.join(os.path.splitext(path)[0], "subagents", name)


def rows(path):
    """Yield a transcript's parsed lines; nothing when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    yield row
    except (OSError, TypeError):
        return


def handed_back(path):
    """Return the text of the last SubagentHandback call in a sub-agent's transcript, or ''."""
    found = ""
    for row in rows(path):
        for block in blocks(row):
            if block.get("type") == "tool_use" and block.get("name") == "SubagentHandback":
                given = block.get("input")
                if isinstance(given, dict) and isinstance(given.get("message"), str):
                    found = given["message"].strip()
    return found


def transcript_of(call):
    """Return the transcript of the sub-agent an Agent call ran, as its return names it, or None."""
    reply = call.get("tool_response")
    said = text_of(reply.get("content") if isinstance(reply, dict) else reply)
    agent_id = reply.get("agentId") if isinstance(reply, dict) else None
    named = re.search(r'as a message from "([A-Za-z0-9_-]+)"', said) or AGENT_ID.search(said)
    return agent_transcript(call.get("transcript_path"), agent_id or (named and named.group(1)))


def reply_of(call):
    """Return the agent's report from an Agent call's PostToolUse input, or ''; never the client's delivery notice.

    A client that returns the report gives it as the response's text. One that delivers it as a message gives a notice
    there, and the report in `handbackReport.text` or in the sub-agent's own SubagentHandback call."""
    reply = call.get("tool_response")
    if isinstance(reply, dict):
        report = reply.get("handbackReport")
        if isinstance(report, dict) and isinstance(report.get("text"), str) and report["text"].strip():
            return report["text"].strip()
    said = text_of(reply.get("content") if isinstance(reply, dict) else reply)
    if said and not NOTICE.search(said):
        return said
    return handed_back(transcript_of(call))


def critic_counts(call):
    """Return (blocking, non-blocking) counts of the quick critic's JSON report, or None when it is not one."""
    found = re.search(r"\{.*\}", reply_of(call), re.DOTALL)
    try:
        findings = json.loads(found.group(0))["findings"] if found else None
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(findings, list):
        return None
    blocking = sum(1 for one in findings if isinstance(one, dict) and one.get("blocking") is True)
    return blocking, len(findings) - blocking


def digest(text):
    """Return the hash a taken report is remembered by."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def taken_path(spec):
    """Return the file that notes, for each reply file, the agent's transcript and the report last taken from it."""
    return os.path.join(spec, ".run", "agents-taken.json")


def taken(spec):
    """Return that note, or {} when it cannot be read."""
    try:
        with open(taken_path(spec), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def note(spec, name, transcript, text):
    """Note where the agent behind a reply file writes; with no transcript, forget it."""
    from loop_md import write_atomic
    held = taken(spec)
    if transcript:
        held[name] = {"transcript": transcript, "taken": digest(handed_back(transcript) or text)}
    elif held.pop(name, None) is None:
        return
    os.makedirs(os.path.dirname(taken_path(spec)), exist_ok=True)
    write_atomic(taken_path(spec), json.dumps(held) + "\n")


def own_transcript(path):
    """Say whether a noted path is still a sub-agent's transcript: its name, its subagents folder, and no link."""
    if not isinstance(path, str):
        return False
    folder, name = os.path.split(path)
    return (re.fullmatch(rf"agent-{SAFE_ID.pattern}\.jsonl", name) is not None
            and os.path.basename(folder) == "subagents" and not os.path.islink(path) and not os.path.islink(folder))


def refresh(spec, reply):
    """Write `reply` again when its agent has handed back a later report than the one taken: the Agent hook sees an
    agent's first return only, not what it hands back when it is resumed."""
    from loop_md import write_atomic
    name = os.path.basename(reply)
    held = taken(spec).get(name)
    if not isinstance(held, dict) or os.path.islink(reply) or not own_transcript(held.get("transcript")):
        return
    text = handed_back(held.get("transcript"))
    if text and digest(text) != held.get("taken"):
        write_atomic(reply, text + "\n")
        note(spec, name, held["transcript"], text)


def save(fields, text, transcript=None):
    """On a quick or lean run only, write a read-only agent's report to `[spec]/.run/reply-*`; return the lines to print."""
    import lean_record
    import quick_record
    from loop_md import write_atomic
    spec = fields["spec"]
    if not (quick_record.is_quick(spec) or lean_record.is_lean(spec)):
        return []
    name = "reply-" + (os.path.basename(fields["findings"]) if fields.get("findings") else f"{fields['agent']}.md")
    note(spec, name, transcript, text)
    if not text:
        return [NO_REPORT]
    path = os.path.join(spec, ".run", name)
    if os.path.islink(path):
        return [f"run-log: reply not saved, {path} is a link"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, text + "\n")
    return [f"reply saved to {path}"]


def replying(fields):
    """Say whether RUN-LOG fields name an agent whose report is saved, with a spec folder that exists."""
    return bool(fields) and fields.get("agent") in REPLIES and os.path.isdir(fields.get("spec", ""))


def keep_reply(call, hook):
    """Save what a read-only agent returned to the Agent call, so the lead never types it again."""
    if call.get("hook_event_name") != "PostToolUse" or launched_in_background(call):
        return []
    tool = call.get("tool_input") if isinstance(call.get("tool_input"), dict) else {}
    fields = hook.run_log_line(tool.get("prompt"))
    return save(fields, reply_of(call), transcript_of(call)) if replying(fields) else []
