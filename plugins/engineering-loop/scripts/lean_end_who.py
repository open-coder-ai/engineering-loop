"""The end block's lines on who built a lean run's change and who else read it."""
import json
import os
import re

from gate_base import CannotCheck
from lean_end_facts import cut, fill, marked, one_line, safe, words
from loop_md import write_atomic

ROWS = 3  # reader rows named in one sentence
NOTE = 240  # characters of a reader's row in the last message: two lines
# what the program adds to a row that names no line or input (lean_reader_reply.row): not the person's
REMARK = re.compile(r" \((?:no such (?:line|file) in the (?:file|project)|no file named|no concrete input"
                    r"|does not say what happens)(?:; [^()]*)?\)$")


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


def ran(spec):
    """Say whether a builder of this run was seen to start: the plugin's hook writes a line for each helper."""
    try:
        with open(os.path.join(spec, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
    except (OSError, ValueError):
        return False
    return any(one.get("stage") == "build" and str(one.get("agent")).endswith("coder-agent")
               for one in events if isinstance(one, dict))


def seen(spec, choice):
    """Return the choice of a builder with what was seen of it."""
    return {**choice, "ran": ran(spec)} if choice else choice


def builder_lines(facts, choice):
    """Return who built it, as far as it was seen, and what says a task called small was not."""
    if not choice:
        return []
    who = builder_name(choice) if choice.get("who") == "helper" and choice.get("ran") else ""
    out = [fill("built", who=who)] if who else [fill("built_here")] if choice.get("who") == "self" else []
    if choice.get("small"):
        what = [fill("signal_" + name) for name in facts.get("signals") or [] if "signal_" + name in words()]
        changed, most = len((facts.get("files") or {}).get("changed") or []), size_limits().get("files")
        if most and changed > most:
            what.append(fill("signal_files", n=changed))
        out += [fill("small_wrong", what=" and ".join(what))] if what else []
    return out


def row_words(rows, limit=300):
    """Return reader rows as words: where, when the row names a line there is, for which input, and what happens."""
    out = []
    for row in rows:
        says = str(row.get("says"))
        file, line = row.get("file"), "" if "no such line" in says else f":{row.get('line')}"
        given = one_line(str(row.get("input") or "").replace("`", ""))
        given = f"with `{given}`: " if given and "no concrete input" not in says else ""
        out.append(marked(safe((f"{file}{line} " if file else "") + given + REMARK.sub("", says), limit)))
    return out


def row_lines(rows, whole=""):
    """Return reader rows a line each. With `whole`, a file that holds them, one of more than two lines gives its first
    sentence and names the file."""
    said = row_words(rows, 700)
    if whole:
        said = [one if len(one) <= NOTE else fill(
            "row_whole", first=cut(re.match(r".*?[.!?](?=\s|\Z)|.*", one)[0], NOTE), file=f"`{whole}`") for one in said]
    return "".join(f"\n  - {one}" for one in said)


def live_rows(reader):
    """Return the reader's rows that bar a pull request."""
    rows = (reader or {}).get("rows") or []
    return [row for row in rows if str(row.get("level")).upper() != "NOTE" and row.get("closed") is not True]


def open_rows(reader):
    """Return the reader's rows that bar a pull request, as words."""
    return row_words(live_rows(reader))


def gone(asked, kept):
    """Return the asked BLOCK rows that the look at the repair no longer holds open."""
    def same(one, row):
        return (row.get("file"), row.get("line")) == (one.get("file"), one.get("line")) \
            and str(row.get("says")).startswith(str(one.get("says")))

    return [one for one in asked if one.get("level") == "BLOCK" and not any(same(one, row) for row in kept)]


def notes_file(ctx, reader):
    """Write the reader's rows whole into the run's folder when one takes more than two lines; return its path, or
    ''."""
    rows = [*((reader or {}).get("repaired") or []), *((reader or {}).get("rows") or [])]
    said = row_words(rows, 4000)
    if all(len(one) <= NOTE for one in said):
        return ""
    path = os.path.join(ctx.run, "reader-notes.md")
    try:
        write_atomic(path, "\n\n".join(said) + "\n")
    except OSError:
        return ""
    return path.replace("\\", "/")


def fixed_lines(rows, whole):
    """Return the line that names what the reader found and the builder repaired, else nothing."""
    if not rows:
        return []
    said = row_lines(rows, whole)
    return [fill("read_fixed", rows=said) if len(rows) == 1 else fill("read_fixed_many", n=len(rows), rows=said)]


def joined(rows):
    """Return the first rows as one text."""
    return "; ".join(rows[:ROWS] + ([f"and {len(rows) - ROWS} more"] if len(rows) > ROWS else []))


def reader_lines(reader, whole=""):
    """Return whether anybody but the author read the change, and what they found (`whole`: as in row_lines)."""
    if not reader:
        return [fill("unread")]
    live, fixed = live_rows(reader), fixed_lines(reader.get("repaired"), whole)
    if live:
        return [*fixed, fill("read_open", rows=row_lines(live, whole))]
    if reader.get("state") != "read":
        why = safe(reader.get("why") or "", 160).rstrip(".")
        said = fill("not_read", why=why) if reader.get("state") == "not-read" and why else fill("unread")
        return [*fixed, said]
    rows = reader.get("rows") or []
    if rows:
        return [*fixed, fill("read_notes", rows=row_lines(rows, whole))]
    return fixed or [fill("read_clean")]


def commits(ctx):
    """Return the run's commits as the words before `on branch`: one, or how many."""
    import lean_end_git
    try:
        count = int(lean_end_git.git(ctx, "rev-list", "--count", f"{ctx.base}..HEAD"))
    except (ValueError, CannotCheck):
        count = 0
    return fill("commits_one") if count == 1 else fill("commits_many", n=count) if count else fill("commits_some")
