"""Read what an agent returned, in either form a client returns it."""
import hashlib
import json
import os
import re

from run_log_background import AGENT_ID
from run_log_notice import blocks

# the client's words in place of a report it delivered as a message (auto mode, Claude Code 2.1.271 and later)
NOTICE = re.compile(r"report was delivered to you as a message\b.*\bSubagentHandback\b", re.DOTALL)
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


def digest(text):
    """Return the hash a taken report is remembered by."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()
