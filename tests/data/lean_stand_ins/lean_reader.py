"""Stand-in for the reader: wanted on a signal or --care; a reply is `clean` or `BLOCK file:line says | input`."""
import re


def wanted(points, facts, settings, flags):
    """Return why one reader reads, or ''."""
    signals = [name for name in facts["signals"] if name in ("public", "data", "security")]
    return f"signal: {', '.join(signals)}" if signals else "asked for" if flags.get("care") else ""


def order(ctx, why):
    """Return the Agent call."""
    return "DO: Agent call: the reader, on the diff."


def take(ctx, reply):
    """Return {"read", "why", "rows"} of a reply."""
    if reply.strip() == "clean":
        return {"read": True, "why": "", "rows": []}
    found = re.match(r"(BLOCK|NOTE) (\S+):(\d+) (.+) \| (.+)", reply.strip())
    if not found:
        return {"read": False, "why": "no reply of the reader", "rows": []}
    level, name, line, says, given = found.groups()
    return {"read": True, "why": "", "rows": [{"level": level, "file": name, "line": int(line), "says": says,
                                               "input": given}]}
