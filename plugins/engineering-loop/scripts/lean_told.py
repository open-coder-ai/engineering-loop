"""What a run has to tell the person before its work: handed to the session's next call of the gate (lean_said), and
held by the last message where nobody can say that it was shown or that the lead passed it on."""
import json
import os
import re

import lean_said

ENOUGH = 0.6  # of a line's words in one message: the lead may say it shorter
ASKING = "AskUserQuestion"


def record(ctx, name, default=None):
    """Return a value of the run's record."""
    import lean_record  # here: the record loads the gate's own modules
    return lean_record.get(ctx.spec, name, default)


def transcript():
    """Return the session's transcript file, or '' where the client keeps none this can find."""
    import lean_builder
    return lean_builder.transcript_of(os.environ)


def owe(ctx, lines, now=""):
    """Note lines the person is to be told and leave them for the gate's hook; one noted before is not noted again.
    `now`: a line that is only of use before the work, so that the last message never holds it."""
    import lean_record
    rows, path = list(record(ctx, "told", [])), transcript()
    known = {row["line"] for row in rows}
    at = os.path.getsize(path) if path and os.path.isfile(path) else 0
    new = [line for line in dict.fromkeys(filter(None, [*lines, now])) if line not in known]
    if new:
        lean_record.put(ctx.spec, "told", rows + [
            {"line": line, "at": at, "in": path, "of": lean_said.session(), "now": line == now} for line in new])
        lean_said.leave(new)


def messages(path, start):
    """Return the words the lead itself wrote to the person since a place in the transcript: its texts and its
    questions, no command and no helper's words; [] when the transcript cannot be read."""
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
        return []
    return found


def words(text):
    """Return the words of a text as they are compared: no mark-up, no case."""
    return re.findall(r"[^\W_]+(?:[-./][^\W_]+)*", str(text).casefold())


def kept(line):
    """Return a line without how to change what it says: of use before the work, and not after."""
    return re.split(r" To (?:change|choose) ", line)[0]


def passed_on(line, said):
    """Say whether one of the messages holds enough of a line; how to change it may be left out."""
    wanted = set(words(kept(line)))
    return any(len(wanted & set(words(one))) >= ENOUGH * len(wanted) for one in said)


def settings(ctx):
    """Return the path of the project's own settings file as a person opens it (a run reads a kept copy)."""
    import loop_paths
    try:
        return loop_paths.locate(ctx.repo)["settings"].replace("\\", "/")
    except (loop_paths.NotSet, OSError, ValueError):
        return "engineering-loop.md"


def unsaid(ctx):
    """Return the lines the last message must hold: neither shown by the client nor written by the lead."""
    path, out = transcript(), []
    for row in [row for row in record(ctx, "told", []) if not row.get("now")]:
        said = messages(path, row["at"] if row.get("in") == path else 0) if path else []
        if not lean_said.shown(row.get("of"), row["line"]) and not passed_on(row["line"], said):
            out.append(kept(row["line"]))
    return out
