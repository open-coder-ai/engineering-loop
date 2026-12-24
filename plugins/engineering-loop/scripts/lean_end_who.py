"""The end block's lines on who built a lean run's change and who else read it."""
from lean_end_facts import fill, safe, words

ROWS = 3  # reader rows spelled out


def builder_models(size):
    """Return every client's model for this size, so that the name never hangs on the process that asks."""
    try:
        import lean_builder
        return [lean_builder.default_model(size, client) for client in lean_builder.table()["models"]]
    except (ImportError, OSError, ValueError, KeyError):
        return []


def size_limits():
    """Return the limits of a small task, or {} when the builder's part cannot say."""
    try:
        import lean_builder
        return lean_builder.table()["small"]
    except (ImportError, OSError, ValueError, KeyError):
        return {}


def builder_name(choice):
    """Return who built, without a model's name; an empty model is the session's own, which the person chose."""
    model = choice.get("model")
    small, middle = builder_models("small"), builder_models("middle")
    if model and model in small:
        return fill("small_model")
    if model and model in middle:
        return fill("middle_model")
    if any(small) or any(middle):
        return fill("chosen_model")
    return fill("small_model" if choice.get("small") else "middle_model")


def builder_lines(facts, choice):
    """Return who built it, and what says a task called small was not."""
    if not choice:
        return []
    out = [fill("built", who=builder_name(choice))]
    if choice.get("small"):
        what = [fill("signal_" + name) for name in facts.get("signals") or [] if "signal_" + name in words()]
        changed, most = len((facts.get("files") or {}).get("changed") or []), size_limits().get("files")
        if most and changed > most:
            what.append(fill("signal_files", n=changed))
        out += [fill("small_wrong", what=" and ".join(what))] if what else []
    return out


def open_rows(reader):
    """Return the reader's rows that bar a pull request, as words."""
    rows = (reader or {}).get("rows") or []
    return [safe(f"{row.get('file')}:{row.get('line')} {row.get('says')}", 140) for row in rows
            if str(row.get("level")).upper() != "NOTE" and row.get("closed") is not True]


def joined(rows):
    """Return the first rows as one text."""
    return "; ".join(rows[:ROWS] + ([f"and {len(rows) - ROWS} more"] if len(rows) > ROWS else []))


def reader_lines(reader):
    """Return whether anybody but the author read the change, and what they found."""
    if not reader:
        return [fill("unread")]
    live = open_rows(reader)
    if live:
        return [fill("read_open", rows=joined(live))]
    if reader.get("state") != "read":
        why = safe(reader.get("why") or "", 160).rstrip(".")
        return [fill("not_read", why=why) if reader.get("state") == "not-read" and why else fill("unread")]
    rows = reader.get("rows") or []
    return [fill("read_notes", n=len(rows)) if rows else fill("read_clean")]
