"""What a step has the person told, looked for in the session's transcript: a run does not go on over words that were
never passed on, and what stays unsaid opens the last message."""
import json
import os
import re

MOST = 2  # times a step is held for the same words
ENOUGH = 0.6  # of a line's words in one message: the lead may say it shorter
ASKING = "AskUserQuestion"


def record(ctx, name, default=None):
    """Return a value of the run's record."""
    import lean_record  # here: the record loads the gate's own modules
    return lean_record.get(ctx.spec, name, default)


def keep(ctx, rows):
    """Keep the lines and how each stands."""
    import lean_record
    if rows != record(ctx, "told", []):
        lean_record.put(ctx.spec, "told", rows)


def transcript():
    """Return the session's transcript file, or '' where the client keeps none this can find."""
    import lean_builder
    return lean_builder.transcript_of(os.environ)


def owe(ctx, lines):
    """Note lines the step now printed has the person told; one that was noted before is not noted again."""
    rows, path = list(record(ctx, "told", [])), transcript()
    known = {row["line"] for row in rows}
    at = os.path.getsize(path) if path and os.path.isfile(path) else 0
    rows += [{"line": line, "at": at, "in": path, "held": 0} for line in dict.fromkeys(lines) if line not in known]
    keep(ctx, rows)


def messages(path, start):
    """Return the words the lead itself wrote to the person since a place in the transcript: its texts and its
    questions, no command and no helper's words; None when the transcript cannot be read."""
    found = []
    try:
        with open(path, "rb") as handle:
            handle.seek(start)
            for raw in handle:
                if b'"assistant"' not in raw:
                    continue
                try:
                    entry = json.loads(raw)
                    if entry.get("type") != "assistant" or entry.get("isSidechain"):
                        continue
                    content = entry["message"]["content"]
                    parts = [{"type": "text", "text": content}] if isinstance(content, str) else content
                    found += [part.get("text") or "" if part.get("type") == "text" else json.dumps(part.get("input"))
                              for part in parts if part.get("type") == "text" or part.get("name") == ASKING]
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except OSError:
        return None
    return found


def words(text):
    """Return the words of a text as they are compared: no mark-up, no case."""
    return re.findall(r"[^\W_]+(?:[-./][^\W_]+)*", str(text).casefold())


def passed_on(line, said):
    """Say whether one of the messages holds enough of a line; how to change it may be left out."""
    wanted = set(words(line.split(" To change ")[0]))
    return any(len(wanted & set(words(one))) >= ENOUGH * len(wanted) for one in said)


def looked(ctx):
    """Return the lines still unsaid, each with `known`: whether the transcript could tell; what was said is noted."""
    rows, path, left, out = record(ctx, "told", []), transcript(), [], []
    for row in rows:
        if row.get("said"):
            left.append(row)
            continue
        said = messages(path, row["at"] if row.get("in") == path else 0) if path else None
        row = {**row, "said": True} if said is not None and passed_on(row["line"], said) else row
        left.append(row)
        out += [] if row.get("said") else [{**row, "known": said is not None}]
    keep(ctx, left)
    return out


def held_up(ctx):
    """Return the step that has the lines said first, or None: when all were, when nobody can tell, or when it was
    asked often enough."""
    open_ = [row for row in looked(ctx) if row["known"] and row["held"] < MOST]
    if not open_:
        return None
    import lean_show as show
    lines = {row["line"] for row in open_}
    keep(ctx, [{**row, "held": row["held"] + 1} if row["line"] in lines else row for row in record(ctx, "told", [])])
    return show.step("told", show.again_line(ctx), 1, lines="\n".join(f"  - {row['line']}" for row in open_))


def unsaid(ctx):
    """Return the lines the last message must hold: never passed on, or nobody can tell."""
    return [row["line"] for row in looked(ctx)]
