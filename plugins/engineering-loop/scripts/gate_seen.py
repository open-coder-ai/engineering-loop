"""The hook's seen counts kept by session: beside a production repo's total counts in hook-seen.json, the same counts
for each session_id the hook input carries, so a run led by an agent can tell an item session's calls (each with the
item-session mark) from the lead's own (none with it). The totals are counted as before; a call whose input has no
usable session_id is in the totals only."""

LIMIT = 200  # a session_id longer than this, or one that is not text, is not kept


def counts(held, name):
    """Return the yes and no counts kept under a name, zero for one that is missing or unreadable."""
    try:
        return {answer: int(held[name][answer]) for answer in ("yes", "no")}
    except (KeyError, ValueError, TypeError):
        return {"yes": 0, "no": 0}


def by_session(previous, session, seen_now):
    """Return the per-session counts of a repo's entry with this call added, or None when there are none to keep."""
    try:
        sessions = {key: value for key, value in previous["sessions"].items() if isinstance(value, dict)}
    except (KeyError, TypeError, AttributeError):
        sessions = {}
    if isinstance(session, str) and 0 < len(session) <= LIMIT:
        held = sessions.get(session, {})
        try:
            calls = int(held["calls"])
        except (KeyError, ValueError, TypeError):
            calls = 0
        entry = {"calls": calls + 1}
        for name, value in seen_now.items():
            entry[name] = counts(held, name)
            entry[name][value] += 1
        sessions[session] = entry
    return sessions or None
