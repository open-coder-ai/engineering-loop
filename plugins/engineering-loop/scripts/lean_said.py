"""What the program tells the person by itself, without the session's model: a step leaves lines in the loop's home for
its session, and the hook of the session's next call hands them out once, as the message a client shows: the gate's, or
the one that records a helper's start.

A line counts as shown only where the client is known to show it: Claude Code in a terminal. Its desktop app, its
remote sessions and `claude -p` run the hook too, and the person may see nothing of it; there the last message holds it.
"""
import contextlib
import hashlib
import json
import os

import loop_paths

FOLDER, SESSION = "said", "CLAUDE_CODE_SESSION_ID"
CLIENT, TERMINAL = "CLAUDE_CODE_ENTRYPOINT", "cli"  # what Claude Code says it was started as
TITLE = "Engineering loop:"
KEPT = 200  # sessions kept; older ones go


def place(session, name):
    """Return a session's file: `waiting`, `shown`, or `card`."""
    number = hashlib.sha256(str(session).encode("utf-8", "replace")).hexdigest()[:24]
    return os.path.join(loop_paths.home(), FOLDER, f"{number}.{name}")


def lines(path):
    """Return the lines a file holds, or []."""
    try:
        with open(path, encoding="utf-8") as handle:
            return [str(line) for line in json.load(handle)]
    except (OSError, ValueError, TypeError):
        return []


def add(path, more):
    """Add lines to a file; a file that cannot be written leaves them unsaid, and nothing else changes."""
    from loop_md import write_atomic
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_atomic(path, json.dumps(list(dict.fromkeys([*lines(path), *more]))))


def tidy():
    """Remove the files of the oldest sessions."""
    top = os.path.join(loop_paths.home(), FOLDER)
    with contextlib.suppress(OSError):
        found = sorted((os.path.join(top, name) for name in os.listdir(top)), key=os.path.getmtime)
        for path in found[:-3 * KEPT]:
            os.remove(path)


def session():
    """Return the id of the session a step runs in, or ''."""
    return os.environ.get(SESSION, "")


def in_terminal():
    """Say whether the client is the one known to show a hook's message."""
    return bool(session()) and os.environ.get(CLIENT) == TERMINAL


def leave(more):
    """Leave lines for the session's next call of the gate."""
    if more and session():
        tidy()
        add(place(session(), "waiting"), more)


def shown(of, line):
    """Say whether a line was shown to the person in a session."""
    return bool(of) and line in lines(place(of, "shown"))


def card_seen(root):
    """Note that the person answered the setup card of a project in this session."""
    if session():
        add(place(session(), "card"), [os.path.realpath(root)])


def after_card(root, name):
    """Say whether this is the run the person answered the setup card for in this session: the card said its lines. It
    is the first run after the card, and no later one."""
    root, path = os.path.realpath(root), place(session(), "card")
    held = lines(path) if session() else []
    if root in held and not any(line.startswith(root + "\n") for line in held):
        add(path, [f"{root}\n{name}"])
        held = lines(path)
    return f"{root}\n{name}" in held


def hand_out(payload, own=""):
    """Print the waiting lines as the hook's own message, once, with what the hook says itself (`own`) after them;
    return whether it printed. Called where the call goes through and the hook has no verdict to give.

    A helper's call is passed by: its messages are not the person's. Whoever takes the file away first hands it out."""
    of = payload.get("session_id")
    if not of or not isinstance(of, str) or payload.get("agent_id"):
        return False
    waiting = place(of, "waiting")
    if not os.path.isfile(waiting):
        return False
    taken = f"{waiting}.{os.getpid()}"
    os.replace(waiting, taken)
    found = lines(taken)
    if found:
        print(json.dumps({"systemMessage": "\n".join([TITLE, *(f"- {line}" for line in found), *filter(None, [own])])}))
        if os.environ.get(CLIENT) == TERMINAL:
            add(place(of, "shown"), found)
    os.remove(taken)
    return bool(found)
