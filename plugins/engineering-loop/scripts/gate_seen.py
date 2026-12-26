"""The hook's seen counts kept by session: beside a production repo's total counts in hook-seen.json, the same counts
for each session_id the hook input carries, so a run led by an agent can tell an item session's calls (each with the
item-session mark) from the lead's own (none with it). The totals are counted as before; a call whose input has no
usable session_id is in the totals only."""

import datetime
import re

LIMIT = 64  # a session_id longer than this, or one that is not text, is not kept
SAFE = re.compile(r"[A-Za-z0-9._:-]+")  # a session_id with any other character is not kept
KEPT = 50  # sessions kept for a repo: the newest by the time of their last call; older ones are dropped on a write


def kept_id(session):
    """Say whether a session_id is one to keep: text of 1 to LIMIT characters that are letters, digits and . _ : -."""
    return isinstance(session, str) and 0 < len(session) <= LIMIT and SAFE.fullmatch(session) is not None


def newest(sessions):
    """Return the sessions with only the KEPT newest, by the time of each one's last call (none given: oldest)."""
    if len(sessions) <= KEPT:
        return sessions
    order = sorted(sessions, key=lambda name: str(sessions[name].get("seen", "")), reverse=True)[:KEPT]
    return {name: sessions[name] for name in order}


def stamp():
    """Return the time of this call in the note's own form."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    if kept_id(session):
        held = sessions.get(session, {})
        try:
            calls = int(held["calls"])
        except (KeyError, ValueError, TypeError):
            calls = 0
        entry = {"calls": calls + 1}
        if isinstance(held.get(DENIES), dict):
            entry[DENIES] = held[DENIES]  # the refusals counted so far stay
        for name, value in seen_now.items():
            entry[name] = counts(held, name)
            entry[name][value] += 1
        entry["seen"] = stamp()
        sessions[session] = entry
    return newest(sessions) or None


# The rule ids a refusal can be counted under: the fixed label a refusal line starts with (the loop's own words, never
# the command's), and the places that refuse with no label. A line with another start is counted under OTHER.
LABELS = ("item approval", "project approval", "split approval", "feature approval", "tests locked", "secret files",
          "loop files", "spec first", "verified", "remote", "base", "item base", "default-merge", "final pull request",
          "specs repo", "git-hooks remove", "loop settings", "protected record", "driver record",
          "commit message", "git identity",
          "account git config", "split", "feature folder", "project mode", "person step",
          "feature checkout", "verify checkout", "git config", "git config could not be read",
          "git config --global or --system", "git config --global, --system or an include path", "gh api write",
          "cannot check", "loop state", "not on a loop branch", "the gate cannot read this command",
          "the gate could not check this commit", "the gate could not check this push", "folder mode",
          "public repository", "gist", "repository secret", "release", "workflow", "token", "secret file", "publish",
          "claude controls", "install", "lean")
OTHER = "other"
DENIES = "denies"  # in a session's entry: {rule id: count}, never a command, a path or an argument


def rule_ids(reason):
    """Return the rule id of each refusal line in a refusal's text, once for each line: its fixed label, else OTHER."""
    found = []
    for line in (reason or "").splitlines():
        if not line.startswith("- "):
            continue
        label = line[2:].removeprefix("[go-on] ").partition(":")[0].strip().casefold()
        label = "commit message" if label.startswith("commit message line ") else label
        found.append(label if label in LABELS else OTHER)
    return found


def denied(previous, session, ids):
    """Return the per-session counts of a repo's entry with one count added for each rule id, or None when none."""
    try:
        sessions = {key: value for key, value in previous["sessions"].items() if isinstance(value, dict)}
    except (KeyError, TypeError, AttributeError):
        sessions = {}
    if kept_id(session) and ids:
        entry = dict(sessions.get(session, {}))
        try:
            held = {key: int(value) for key, value in entry[DENIES].items() if isinstance(key, str)}
        except (KeyError, ValueError, TypeError, AttributeError):
            held = {}
        for rule in ids:
            held[rule] = held.get(rule, 0) + 1
        entry[DENIES] = held
        entry["seen"] = stamp()
        sessions[session] = entry
    return newest(sessions) or None
