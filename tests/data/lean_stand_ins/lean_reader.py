"""Stand-in for the reader: wanted on a signal or --care; a reply is `clean` or `BLOCK file:line says | input`."""
import os
import re


def wanted(points, facts, settings, flags):
    """Return why one reader reads, or ''."""
    assert "touches" in points, "wanted gets the whole points record"
    seen = {*facts["signals"], *points["touches"]}
    signals = [name for name in ("public", "data", "security") if name in seen]
    return f"signal: {', '.join(signals)}" if signals else "asked for" if flags.get("care") else ""


def _reply():
    return os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "reader-reply")


def order(ctx, why, rows=None):
    """Return the Agent call; an earlier reading's return counts no more."""
    if os.path.exists(_reply()):
        os.remove(_reply())
    return "DO: Agent call: the reader, on the diff." + "".join(f" Open: {row['says']}." for row in rows or [])


def received(ctx):
    """Say whether the hook kept a return of the reader."""
    return os.path.exists(_reply())


def take(ctx):
    """Return {"read", "why", "rows"} of the kept return."""
    with open(_reply(), encoding="utf-8") as handle:
        reply = handle.read()
    if reply.strip() == "clean":
        return {"read": True, "why": "", "rows": []}
    found = re.match(r"(BLOCK|NOTE) (\S+):(\d+) (.+) \| (.+)", reply.strip())
    if not found:
        return {"read": False, "why": "no reply of the reader", "rows": []}
    level, name, line, says, given = found.groups()
    return {"read": True, "why": "", "rows": [{"level": level, "file": name, "line": int(line), "says": says,
                                               "input": given}]}
