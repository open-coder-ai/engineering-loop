"""Whether the person saw a printed card: told once by the stop hook when no answer of the lead holds it.

The mark lies in the temporary folder: nothing is kept in the loop's home or the project before the person's yes."""
import hashlib
import json
import os
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def place(session):
    """Return the mark's file for a session."""
    number = hashlib.sha256(session.encode("utf-8", "replace")).hexdigest()[:24]
    return os.path.join(tempfile.gettempdir(), f"engineering-loop-card-{number}")


def words():
    """Return the card's words."""
    with open(os.path.join(HERE, "onboard_card.json"), encoding="utf-8") as handle:
        return json.load(handle)


def mark(session=None):
    """Note that a card was printed in this session."""
    session = session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if session:
        try:
            os.close(os.open(place(session), os.O_CREAT | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600))
        except OSError:
            pass  # without the mark nobody is reminded, and nothing else changes


def said(transcript, title):
    """Say whether an answer or a question of the lead in the session's transcript holds the card's title; None when
    the transcript cannot be read."""
    try:
        with open(transcript, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if title not in line or '"assistant"' not in line:
                    continue
                entry = json.loads(line)
                content = (entry.get("message") or {}).get("content") if entry.get("type") == "assistant" else None
                parts = [content] if isinstance(content, str) else [
                    part.get("text") or "" if part.get("type") == "text" else json.dumps(part.get("input") or {})
                    for part in content or [] if isinstance(part, dict) and part.get("type") in ("text", "tool_use")]
                if any(title in part for part in parts):
                    return True
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return False


def dropped(event):
    """Return, once, the reason to hold a stop when the card was printed in this session and never shown, else ''."""
    session = event.get("session_id")
    if not session or event.get("stop_hook_active"):
        return ""
    try:
        os.remove(place(session))
    except OSError:
        return ""  # none was printed, or it was looked at already
    title = words()["title"]
    if title in str(event.get("last_assistant_message") or ""):
        return ""
    return words()["missing"] if said(event.get("transcript_path") or "", title) is False else ""
