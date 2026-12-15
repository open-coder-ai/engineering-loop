"""Read what a session used: its result line and its transcript, added into the project's counts."""
import contextlib
import datetime
import json
import math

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


def usage_of(output):
    """Return (all tokens, cache-read tokens) a session's JSON output reports, or None when it reports none.

    All tokens are input, output, cache-creation and cache-read: every one of them counts against the budget.
    """
    try:
        data = json.loads(output)
    except ValueError:
        return None
    for item in reversed(data if isinstance(data, list) else [data]):
        usage = item.get("usage") if isinstance(item, dict) else None
        counts = [usage.get(key) for key in ("input_tokens", "output_tokens")] if isinstance(usage, dict) else [None]
        if all(type(number) is int and number >= 0 for number in counts):
            extra = [usage.get(key) for key in ("cache_creation_input_tokens", "cache_read_input_tokens")]
            extra = [number if type(number) is int and number >= 0 else 0 for number in extra]
            return sum(counts) + sum(extra), extra[1]
    return None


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


def add_probe(totals, output):
    """Add a probe session's tokens and cost to the totals, not to the item-session count the budget limits.

    A probe is the preflight's own check, not work on an item, so it never uses up the project's session budget
    (and never makes a measured or costed item session look unreported); what it spent still counts toward the
    token and usd budgets, and `probe_sessions` says how many ran.
    """
    scratch = {"sessions_measured": 0, "tokens": None}
    add_usage(scratch, output)
    totals["probe_sessions"] = totals.get("probe_sessions", 0) + 1
    totals["tokens"] = None if scratch["tokens"] is None and totals["tokens"] is None else (
        (totals["tokens"] or 0) + (scratch["tokens"] or 0))
    totals["cache_read_tokens"] = totals.get("cache_read_tokens", 0) + scratch.get("cache_read_tokens", 0)
    totals["usd"] = totals.get("usd", 0.0) + scratch.get("usd", 0.0)


def project_seconds_left(ctx, status):
    """Return the seconds left of the project's hours budget, infinity when it has none."""
    hours = ctx["cfg"]["limits"]["hours"]
    if hours is None:
        return math.inf
    spent = datetime.datetime.now(datetime.timezone.utc) - loop_paths.parse_utc(status["totals"]["started_at"])
    return hours * 3600 - spent.total_seconds()
