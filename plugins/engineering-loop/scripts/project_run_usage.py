"""Read what a session used: its result line and its transcript, added into the project's counts."""
import contextlib
import datetime
import json
import math
import re

import loop_paths


MAX_COST = 10 ** 6
MAX_TOKENS = 10 ** 9  # a row claiming more than this in one count is not believed


def result_of_output(output):
    """Return the last JSON object of a session's output (the CLI's result), or None."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    return next((item for item in reversed(data if isinstance(data, list) else [data]) if isinstance(item, dict)), None)


def counted(usage, keys):
    """Return the counts of a usage dict for keys (a missing or invalid one is 0), or None when it is no dict."""
    if not isinstance(usage, dict):
        return None
    return [usage.get(key) if type(usage.get(key)) is int and usage.get(key) >= 0 else 0 for key in keys]


def last_call_usage(rows):
    """Return (all tokens, cache reads) of the last row that reports input and output tokens: one call, or a result
    that holds the session's total (the old reading)."""
    for item in reversed(rows):
        usage = item.get("usage") if isinstance(item, dict) else None
        counts = [usage.get(key) for key in ("input_tokens", "output_tokens")] if isinstance(usage, dict) else [None]
        if all(type(number) is int and number >= 0 for number in counts):
            extra = counted(usage, ("cache_creation_input_tokens", "cache_read_input_tokens"))
            return sum(counts) + sum(extra), extra[1]
    return None


def model_usage_total(rows):
    """Return (all tokens, cache reads) from the result's modelUsage, summed over its models (sub-agents included)."""
    for item in reversed(rows):
        models = item.get("modelUsage") if isinstance(item, dict) else None
        if isinstance(models, dict) and models:
            each = [counted(one, ("inputTokens", "outputTokens", "cacheCreationInputTokens", "cacheReadInputTokens"))
                    for one in models.values()]
            if all(one is not None for one in each):
                return sum(sum(one) for one in each), sum(one[3] for one in each)
    return None


def messages_total(rows):
    """Return (all tokens, cache reads) of every API message the rows hold, each counted once (one message appears in
    several rows with the same id), or None when no row is a message with an id and usage."""
    seen = {}
    for item in rows:
        message = item.get("message") if isinstance(item, dict) else None
        usage = message.get("usage") if isinstance(message, dict) else None
        counts = counted(usage, ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                 "cache_read_input_tokens"))
        if counts is not None and isinstance(message.get("id"), str):
            seen[message["id"]] = counts
    return (sum(sum(one) for one in seen.values()), sum(one[3] for one in seen.values())) if seen else None


def usage_of(output):
    """Return (all tokens, cache-read tokens) a session's JSON output reports, or None when it reports none.

    All tokens are input, output, cache-creation and cache-read: every one of them counts against the budget. The
    session's total is the largest of what its readings give: its last call's usage, the sum of its result's
    modelUsage, and the sum of every API message in its rows, each once (the last call alone misses the rest).
    """
    try:
        data = json.loads(output)
    except ValueError:
        return None
    rows = data if isinstance(data, list) else [data]
    found = [one for one in (last_call_usage(rows), model_usage_total(rows), messages_total(rows)) if one]
    return max(found) if found else None


def cost_of(output):
    """Return the USD a session's JSON output reports as total_cost_usd, or None when it reports none."""
    item = result_of_output(output)
    cost = item.get("total_cost_usd") if item else None
    return float(cost) if type(cost) in (int, float) and math.isfinite(cost) and cost >= 0 else None


def first_session(path):
    """Return the sessionId of the first row of a transcript that has one, or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for _, line in zip(range(20), handle):
                with contextlib.suppress(ValueError):
                    row = json.loads(line)
                    if isinstance(row, dict) and isinstance(row.get("sessionId"), str):
                        return row["sessionId"]
    except OSError:
        pass
    return None


def transcript_usage(paths, session_id):
    """Return what the transcripts record for a session, or None when they hold no assistant message.

    One API message appears in several rows (one per content block) with the same id and usage, so it is counted
    once. {"tokens": input + output + cache creation + cache read, "cache_read", "cost": the last cost-state
    totalCostUSD, which covers the sub-agents, or None when no transcript records one, "messages"}.
    """
    messages, cost = {}, None
    for path in paths:
        try:
            handle = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("sessionId", session_id) != session_id:
                    continue
                message = row.get("message")
                if row.get("type") == "assistant" and isinstance(message, dict) and isinstance(
                        message.get("usage"), dict):
                    key = str(message.get("id") or row.get("requestId") or row.get("uuid") or len(messages))
                    messages[key] = message["usage"]
                elif row.get("type") == "cost-state":
                    value = row.get("totalCostUSD")
                    if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= MAX_COST:
                        cost = value
    if not messages:
        return None
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    counted = [[usage[key] if type(usage.get(key)) is int and 0 <= usage[key] <= MAX_TOKENS else 0 for key in keys]
               for usage in messages.values()]
    return {"tokens": sum(sum(row) for row in counted), "cache_read": sum(row[3] for row in counted), "cost": cost,
            "messages": len(messages)}


def capped_usd(per_session, left):
    """Return the lower of a per-session dollar cap and what is left of the project's, either of them None."""
    return per_session if left is None else left if per_session is None else min(per_session, left)


def add_usage(totals, output, recovered=None):
    """Add the tokens and cost a session's output reports to the totals; a session that reports none is unmeasured.

    `recovered` is what its transcripts record, used only when the output reports no usage. Its cost is the
    cost-state of the main transcript; with none, the session stays uncosted and the usd total a lower bound.
    """
    measured = usage_of(output)
    if measured is None and recovered:
        measured = (recovered["tokens"], recovered["cache_read"])
        totals["sessions_recovered"] = totals.get("sessions_recovered", 0) + 1
    if measured is not None:
        totals["sessions_measured"] += 1
        totals["tokens"] = (totals["tokens"] or 0) + measured[0]
        totals["cache_read_tokens"] = totals.get("cache_read_tokens", 0) + measured[1]
    cost = cost_of(output)
    if cost is None and recovered and usage_of(output) is None:
        cost = recovered["cost"]
    if cost is not None:
        totals["sessions_costed"] = totals.get("sessions_costed", 0) + 1
        totals["usd"] = totals.get("usd", 0.0) + cost


def project_seconds_left(ctx, status):
    """Return the seconds left of the project's hours budget, infinity when it has none."""
    hours = ctx["cfg"]["limits"]["hours"]
    if hours is None:
        return math.inf
    spent = datetime.datetime.now(datetime.timezone.utc) - loop_paths.parse_utc(status["totals"]["started_at"])
    return hours * 3600 - spent.total_seconds()


AGENT_TOOLS = ("Agent", "Task")  # the tool calls that start a subagent


def subagent_left(text):
    """Return whether a session's stream output ends with a subagent that had not reported back (best-effort).

    Print mode stops background work after its idle ceiling and drops the partial result, so a session whose
    orchestrator ended its turn while the verifier ran leaves no result. The rows read: a `task_started` system row
    opens a task, a `task_notification` row closes it; when a stream carries no task rows, a subagent call made with
    `run_in_background` that no notification answers counts. Anything unreadable counts as none.
    """
    started, finished, launched = set(), set(), 0
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get("type") == "system" and row.get("subtype") in ("task_started", "task_notification"):
            kind, task = str(row.get("task_type") or "agent"), row.get("task_id")
            if "agent" in kind and isinstance(task, str):
                (started if row["subtype"] == "task_started" else finished).add(task)
            continue
        message = row.get("message")
        for part in message.get("content") if isinstance(message, dict) and isinstance(message.get("content"), list) \
                else []:
            if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") in AGENT_TOOLS \
                    and isinstance(part.get("input"), dict) and part["input"].get("run_in_background") is True:
                launched += 1
    return bool(started - finished) if started else launched > len(finished)


STILL_RUNNING = re.compile(r"Background tasks still running \d+m after the last turn \((.{1,400}?)\); stopping them")
SUBAGENT_NAME = re.compile(r'subagent "([^"\r\n]{1,120})"')


def stopped_subagents(err):
    """Return the names of the subagents print mode stopped, from the line it writes to a session's stderr."""
    return [name for line in err.splitlines() for found in STILL_RUNNING.finditer(line)
            for name in SUBAGENT_NAME.findall(found.group(1))]


def subagent_seen(entry, output, err=""):
    """Note on the item a finished session that ended with a subagent running (stderr first, then stream rows).

    Print mode says on stderr which subagents it stopped; a stream-json run is also read for subagents that
    never reported. The output is returned.
    """
    names = stopped_subagents(err)
    if entry is not None and (names or subagent_left(output)):
        entry["subagent_ended"] = entry.get("subagent_ended", 0) + 1  # the reason says so if no result comes
        entry["subagent_names"] = [*entry.get("subagent_names", []), *names][-3:]
    return output


def ended_reason(entry):
    """Return why an item that has used its two sessions has no result."""
    if not entry.get("subagent_ended"):
        return "ended twice without a result"
    named = ", ".join(f'"{name}"' for name in entry.get("subagent_names") or [])
    return ("a session ended while a subagent was running" + (f" ({named})" if named else "") + ", and the item has "
            "no result: in print mode a subagent runs in the foreground, and a turn never ends while one is live")
