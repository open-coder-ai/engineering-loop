"""Tokens that reach the run log after an agent's return: a later `usage` event fills a return that has none."""


def fill_late_tokens(events):
    """Return the events with each `agent` return that has no tokens given those of the first `usage` event after it
    for the same stage, agent, task and findings file. A `usage` event before the return was the return's own (read
    when the return is written), and one after a return that has tokens fills nothing. Nothing is changed in place."""
    out, empty = [], []
    for event in events:
        if event["kind"] == "agent" and type(event.get("tokens")) is not int:
            event = dict(event)
            empty.append(event)
        elif event["kind"] == "usage" and type(event.get("tokens")) is int:
            key = (event.get("stage"), event.get("agent"), event.get("task"), event.get("findings_file"))
            for waiting in empty:
                if (waiting.get("stage"), waiting.get("agent"), waiting.get("task"), waiting.get("read")) == key:
                    waiting["tokens"] = event["tokens"]
                    empty.remove(waiting)
                    break
        out.append(event)
    return out


def needs_late_tokens(events, stage, agent, task, rel):
    """Say whether a return of the stage, agent, task and findings file has no tokens, and none came after it."""
    waiting = [event for event in fill_late_tokens(events) if event["kind"] == "agent" and event.get("stage") == stage
               and event.get("agent") == agent and event.get("task") == task and event.get("read") == rel
               and type(event.get("tokens")) is not int]
    return bool(waiting)
