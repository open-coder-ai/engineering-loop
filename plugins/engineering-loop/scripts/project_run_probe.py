"""The tokens and cost of a preflight probe session, kept apart from the item-session counts the budget limits."""
from project_run_usage import add_usage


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
    totals["probe_usd"] = totals.get("probe_usd", 0.0) + scratch.get("usd", 0.0)  # kept apart: a probe's own spend


def item_totals(status):
    """Return the status totals without what the preflight's probe sessions spent: the item sessions' spend alone."""
    totals = dict((status or {}).get("totals") or {})
    totals["usd"] = max(round(totals.get("usd", 0.0) - totals.get("probe_usd", 0.0), 6), 0.0)
    return totals
