"""Gate: from a PreToolUse hook input, whether the call is the main session's or a sub-agent's, and which item's.

Claude Code's hooks reference (code.claude.com/docs/en/hooks, "Common input fields") gives every hook session_id,
transcript_path, cwd, permission_mode and hook_event_name, and two more for agents: agent_id, "Unique identifier for
the subagent or in-process teammate the hook fires in", and agent_type, "Present when the session uses `--agent` or
the hook fires inside a subagent". So agent_id marks a sub-agent's (or a teammate's) call, and agent_type alone does
not: a main session started with --agent carries it too. The reference does not say whether a sub-agent's call
carries the main session's session_id and transcript_path, nor whether a plugin's agent_type is namespaced; nothing
here depends on either. No field names an item: which item a sub-agent works on comes from a record the step scripts
keep (an agent id bound to an item, or the folder an item works in), never from the call alone.

The driver's item-session mark (gate_unread.ITEM_SESSION) stays as it is for driver mode; in_item reads both.
"""
import os

import gate_unread
import loop_paths

MAIN, AGENT, UNKNOWN = "main", "agent", "unknown"
ITEM_AGENT = "item-worker"
PLUGIN = "engineering-loop"
LONGEST_ID = 200


class Caller:
    """Who made a tool call: kind (MAIN, AGENT or UNKNOWN), with the agent id and type and the session id as given."""

    __slots__ = ("kind", "agent_id", "agent_type", "session_id")

    def __init__(self, kind, agent_id=None, agent_type=None, session_id=None):
        self.kind, self.agent_id, self.agent_type, self.session_id = kind, agent_id, agent_type, session_id

    def __repr__(self):
        return f"Caller({self.kind!r}, {self.agent_id!r}, {self.agent_type!r}, {self.session_id!r})"


def plain_word(value):
    """Say whether value is a non-empty string of printable characters with no space, short enough to be an id."""
    return isinstance(value, str) and 0 < len(value) <= LONGEST_ID and value.isprintable() \
        and not any(char.isspace() for char in value)


def caller(payload):
    """Return the Caller of a PreToolUse hook input: MAIN when it has no agent_id, AGENT when it has a well-formed
    one, UNKNOWN when the input is not an object or a field the gate reads here is malformed (fail closed)."""
    if not isinstance(payload, dict):
        return Caller(UNKNOWN)
    session = payload.get("session_id")
    session = session if plain_word(session) else None
    bad_type = "agent_type" in payload and not plain_word(payload["agent_type"])
    agent_type = payload.get("agent_type") if not bad_type else None
    if "agent_id" not in payload:
        return Caller(UNKNOWN if bad_type else MAIN, None, agent_type, session)
    agent_id = payload["agent_id"]
    if not plain_word(agent_id) or bad_type:
        return Caller(UNKNOWN, None, agent_type, session)
    return Caller(AGENT, agent_id, agent_type, session)


def is_item_agent(who, name=ITEM_AGENT):
    """Say whether a Caller is a sub-agent of the item agent's definition (bare, or under the plugin's name)."""
    return who.kind == AGENT and who.agent_type in (name, f"{PLUGIN}:{name}")


def in_item(payload):
    """Say whether a call is an item's work, held to an item session's rules: the driver's mark is set, or the call is
    not plainly the main session's (any sub-agent, and an input the gate cannot read, fail closed)."""
    return gate_unread.item_session() or caller(payload).kind != MAIN


def real(path):
    """Return the real, case-normalised form of a path, or None when it is not a non-empty string."""
    if not isinstance(path, str) or not path:
        return None
    return os.path.normcase(os.path.realpath(os.path.expanduser(path)))


def inside(path, folder):
    """Say whether path is folder or below it (both real)."""
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


def item_by_folder(cwd, folders):
    """Return the item whose folder holds cwd, from {folder: item}, or None when none or more than one item does."""
    where = real(cwd)
    if where is None or not isinstance(folders, dict):
        return None
    found = {item for folder, item in folders.items() if (real(folder) is not None and inside(where, real(folder)))}
    return found.pop() if len(found) == 1 else None


def item_of(payload, bound=None, folders=None, name=ITEM_AGENT):
    """Return the item a call works on, or None: only for the item agent's sub-agent; from bound ({agent id: item},
    the step scripts' record) and folders ({folder: item}, by the input's cwd). When both give an item they must
    agree; an id that is not an item id (W001, R2) gives None."""
    who = caller(payload)
    if not is_item_agent(who, name):
        return None
    by_id = (bound or {}).get(who.agent_id) if isinstance(bound, dict) else None
    by_folder = item_by_folder(payload.get("cwd"), folders) if folders else None
    if by_id is not None and by_folder is not None and by_id != by_folder:
        return None
    item = by_id if by_id is not None else by_folder
    return item if isinstance(item, str) and loop_paths.ITEM_ID.fullmatch(item) else None
