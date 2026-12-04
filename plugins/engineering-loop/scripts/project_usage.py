"""What a project's lead session and each of its sub-agents spent, read from the transcripts Claude Code writes.

Where the files are (Claude Code docs, sub-agents page, "Resume subagents"; hooks page, SubagentStop's
`agent_transcript_path`): a sub-agent's transcript is <projects>/<project>/<sessionId>/subagents/agent-<agentId>.jsonl,
beside the lead's <projects>/<project>/<sessionId>.jsonl. The docs do not give the rows' format. What this module
reads from them was measured on Claude Code 2.1.336 (one `claude -p` run with one sub-agent):
- a sub-agent's rows carry the lead's sessionId and its own agentId; its assistant rows carry message.usage, one row
  per content block with the same message id, as the lead's do (project_run.transcript_usage counts each once);
- a sub-agent's transcript holds no cost row, so a sub-agent's dollars alone are unmeasured;
- the lead's last `cost-state` row (totalCostUSD) covers its sub-agents: its modelUsage tokens equalled the lead's
  and the sub-agent's transcripts summed;
- <agent>.meta.json beside it holds agentType and finished;
- the Agent tool's result and the hooks' usage cover a sub-agent's final request only (hooks page, PostToolUse), so
  they are not read here.
Turns are counted as API requests (distinct message ids); `claude -p` reported num_turns 1 for a lead of 3 requests,
so the two are not the same number.
"""
import contextlib
import glob
import json
import os
import re

import project_run

NAME = re.compile(r"[A-Za-z0-9_-]{1,128}")  # a session or agent id; anything else is never put in a path
AGENT_FILE = re.compile(r"agent-([A-Za-z0-9_-]{1,128})\.jsonl")


def valid(name):
    """Say whether a session or agent id is safe to look up."""
    return isinstance(name, str) and NAME.fullmatch(name) is not None


def is_agent_path(path):
    """Say whether a transcript path is a sub-agent's (it sits in a subagents folder)."""
    return "subagents" in os.path.normpath(path).split(os.sep)[:-1]


def agent_id_of(path):
    """Return the agent id a sub-agent transcript's file name gives, or None."""
    found = AGENT_FILE.fullmatch(os.path.basename(path))
    return found.group(1) if found else None


def agent_meta(path):
    """Return {"agent_type", "finished"} from the .meta.json beside a sub-agent transcript; None where unreadable."""
    meta = None
    with contextlib.suppress(OSError, ValueError):
        with open(path[: -len(".jsonl")] + ".meta.json", encoding="utf-8") as handle:
            meta = json.load(handle)
    meta = meta if isinstance(meta, dict) else {}
    kind, finished = meta.get("agentType"), meta.get("finished")
    return {"agent_type": kind if isinstance(kind, str) else None,
            "finished": finished if isinstance(finished, bool) else None}


def part(paths, session_id):
    """Return {"tokens", "cache_read", "requests"} the transcripts record for a session, or None when none."""
    found = project_run.transcript_usage(paths, session_id)
    if found is None:
        return None
    return {"tokens": found["tokens"], "cache_read": found["cache_read"], "requests": found["messages"]}


def agent_entry(path, session_id):
    """Return one sub-agent's usage from its transcript, or None when it records no request.

    usd is None: no transcript records a sub-agent's own dollars (module docstring).
    """
    found = part([path], session_id)
    if found is None:
        return None
    return {"agent_id": agent_id_of(path), **agent_meta(path), **found, "usd": None}


def find_agent(agent_id, session_id=None):
    """Return the transcript of a sub-agent by its id, within one session when given; None when not exactly one."""
    if not valid(agent_id) or (session_id is not None and not valid(session_id)):
        return None
    root = glob.escape(project_run.projects_root())
    session = glob.escape(session_id) if session_id else "*"
    found = glob.glob(os.path.join(root, "*", session, "**", "subagents", f"agent-{agent_id}.jsonl"),
                      recursive=True)
    return found[0] if len(found) == 1 else None


def agent_usage(agent_id, session_id=None):
    """Return what one sub-agent spent (see agent_entry), or None when its transcript is missing or ambiguous."""
    path = find_agent(agent_id, session_id)
    if path is None:
        return None
    owner = session_id or project_run.first_session(path)
    return agent_entry(path, owner) if owner else None


def session_usage(session_id, since=None):
    """Return what a lead session and each of its sub-agents spent, or None when its transcripts record nothing.

    {"session_id", "lead": the lead's own requests, "agents": {agent id: agent_entry}, "tokens", "cache_read",
    "requests": the lead and every sub-agent, each message counted once, "usd": the lead's last cost-state, which
    covers its sub-agents, or None when no transcript records one}. `since` is project_run.transcripts_of's.
    """
    if not valid(session_id):
        return None
    paths = project_run.transcripts_of(session_id, since)
    whole = project_run.transcript_usage(paths, session_id)
    if whole is None:
        return None
    lead_paths = [path for path in paths if not is_agent_path(path)]
    agents = {}
    for path in paths:
        if is_agent_path(path):
            entry = agent_entry(path, session_id)
            if entry is not None:
                agents[entry["agent_id"] or path] = entry
    lead = project_run.transcript_usage(lead_paths, session_id)
    return {"session_id": session_id, "lead": part(lead_paths, session_id), "agents": agents,
            "tokens": whole["tokens"], "cache_read": whole["cache_read"], "requests": whole["messages"],
            "usd": lead["cost"] if lead else None}


def project_usage(session_ids, since=None):
    """Return the project's total across its lead sessions (a new one starts after a crash) and their sub-agents.

    {"tokens", "cache_read", "requests", "usd": the sum of the sessions' dollars, "usd_complete": False when a
    session with usage records no dollars (usd is then a lower bound, as the driver's total is), "sessions_measured",
    "sessions_costed", "agents", "sessions": {id: session_usage or None}}. An id given twice is counted once.
    """
    totals = {"tokens": 0, "cache_read": 0, "requests": 0, "usd": 0.0, "usd_complete": True,
              "sessions_measured": 0, "sessions_costed": 0, "agents": 0, "sessions": {}}
    for session_id in dict.fromkeys(session_ids or ()):
        found = session_usage(session_id, since)
        totals["sessions"][session_id] = found
        if found is None:
            continue
        totals["sessions_measured"] += 1
        totals["agents"] += len(found["agents"])
        for key in ("tokens", "cache_read", "requests"):
            totals[key] += found[key]
        if found["usd"] is None:
            totals["usd_complete"] = False
        else:
            totals["sessions_costed"] += 1
            totals["usd"] += found["usd"]
    return totals
