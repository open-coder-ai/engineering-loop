"""The end block's lines on who built a lean run's change and who else read it."""
from gate_base import CannotCheck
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
    """Return who built, without a model's name, or "" when no name would be true."""
    model = choice.get("model")
    small, middle = builder_models("small"), builder_models("middle")
    if str(choice.get("why") or "").startswith("You named "):  # a flag or the Models line, in the builder's words
        return fill("chosen_model")
    if model and model in small:
        return fill("small_model")
    if model and model in middle:
        return fill("middle_model")
    if any(small) or any(middle):
        return fill("chosen_model") if model else ""  # no name: the session's own model, which nobody chose here
    return fill("small_model" if choice.get("small") else "middle_model")


def builder_lines(facts, choice):
    """Return who built it, and what says a task called small was not."""
    if not choice:
        return []
    who = builder_name(choice)
    out = [fill("built", who=who)] if who else []
    if choice.get("small"):
        what = [fill("signal_" + name) for name in facts.get("signals") or [] if "signal_" + name in words()]
        changed, most = len((facts.get("files") or {}).get("changed") or []), size_limits().get("files")
        if most and changed > most:
            what.append(fill("signal_files", n=changed))
        out += [fill("small_wrong", what=" and ".join(what))] if what else []
    return out


def row_words(rows):
    """Return reader rows as words."""
    return [safe(f"{row.get('file')}:{row.get('line')} {row.get('says')}", 140) for row in rows]


def open_rows(reader):
    """Return the reader's rows that bar a pull request, as words."""
    rows = (reader or {}).get("rows") or []
    return row_words([row for row in rows if str(row.get("level")).upper() != "NOTE" and row.get("closed") is not True])


def gone(asked, kept):
    """Return the asked BLOCK rows that the look at the repair no longer holds open."""
    def same(one, row):
        return (row.get("file"), row.get("line")) == (one.get("file"), one.get("line")) \
            and str(row.get("says")).startswith(str(one.get("says")))

    return [one for one in asked if one.get("level") == "BLOCK" and not any(same(one, row) for row in kept)]


def fixed_lines(rows):
    """Return the line that names what the reader found and the builder repaired, else nothing."""
    if not rows:
        return []
    said = joined([safe(f"{row.get('file')}:{row.get('line')} {row.get('says')}", 90).rstrip(".")
                   for row in rows])
    return [fill("read_fixed", rows=said) if len(rows) == 1 else fill("read_fixed_many", n=len(rows), rows=said)]


def joined(rows):
    """Return the first rows as one text."""
    return "; ".join(rows[:ROWS] + ([f"and {len(rows) - ROWS} more"] if len(rows) > ROWS else []))


def reader_lines(reader):
    """Return whether anybody but the author read the change, and what they found."""
    if not reader:
        return [fill("unread")]
    live, fixed = open_rows(reader), fixed_lines(reader.get("repaired"))
    if live:
        return [*fixed, fill("read_open", rows=joined(live))]
    if reader.get("state") != "read":
        why = safe(reader.get("why") or "", 160).rstrip(".")
        said = fill("not_read", why=why) if reader.get("state") == "not-read" and why else fill("unread")
        return [*fixed, said]
    rows = reader.get("rows") or []
    if rows:
        return [*fixed, fill("read_notes", rows=joined(row_words(rows)).rstrip("."))]
    return fixed or [fill("read_clean")]


def commits(ctx):
    """Return the run's commits as the words before `on branch`: one, or how many."""
    import lean_end_git
    try:
        count = int(lean_end_git.git(ctx, "rev-list", "--count", f"{ctx.base}..HEAD"))
    except (ValueError, CannotCheck):
        count = 0
    return fill("commits_one") if count == 1 else fill("commits_many", n=count) if count else fill("commits_some")
