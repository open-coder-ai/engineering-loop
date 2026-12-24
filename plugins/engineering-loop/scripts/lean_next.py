"""Which step of a lean run is next: one function a state, chosen by a table from what the record holds."""
import os

import lean_check
import lean_points
import lean_show as show
from loop_md import write_atomic

TRIES = 3


class Changed(Exception):
    """points.md was edited after the builder was chosen."""


def recorded(ctx):
    """Return the recorded points, after checking that points.md is still what they were read from."""
    import lean_record
    held = lean_record.get(ctx.spec, "points")
    body = show.read(show.at(ctx, "points.md"))
    if body is None or show.digest(body) != held["sha256"]:
        raise Changed
    return held


def choose(ctx, held):
    """Ask who builds, record it and return the build step."""
    import lean_builder
    import lean_record
    choice = lean_builder.choose(held["points"], held["files"], held["touches"], ctx.settings, ctx.flags,
                                 lean_builder.session_model(ctx))
    lean_record.put(ctx.spec, "choice", choice)
    lean_record.put(ctx.spec, "tries", 0)
    lean_record.put(ctx.spec, "step", "build")
    return show.build(ctx, held, choice)


def on_points(ctx):
    """Read points.md: every sentence of the request in a point, then choose the builder."""
    import lean_record
    body = show.read(show.at(ctx, "points.md"))
    if body is None:
        return show.points(ctx)
    request = show.read(show.at(ctx, "request.md")) if ctx.flags.get("issue") else ""
    try:
        held = lean_points.parse_points(body, request or "")
    except lean_points.Wrong as wrong:
        return show.points(ctx, 1, "points-wrong", why=wrong)
    lacking = lean_points.missing(held["request"], held["points"])
    if lacking:
        named = "\n".join(f"  \"{one[:160]}\"" for one in lacking[:3])
        return show.step("missing", show.again_line(ctx), 1, count=len(lacking), sentences=named, run=ctx.run)
    write_atomic(show.at(ctx, "points.kept.md"), body)
    lean_record.put(ctx.spec, "points", {**held, "sha256": show.digest(body)})
    return choose(ctx, held)


def on_build(ctx):
    """After the builder wrote shown.md: take the facts. Before that, say the same build step again."""
    import lean_record
    held = recorded(ctx)
    choice = lean_record.get(ctx.spec, "choice")
    body = show.read(show.at(ctx, "shown.md"))
    if body is None:
        return show.build(ctx, held, choice)
    try:
        lean_points.parse_shown(body, held["points"])
    except lean_points.Wrong as wrong:
        return show.step("shown-wrong", show.again_line(ctx), 1, why=wrong, run=ctx.run)
    return judge(ctx)


def fix_step(ctx, rows):
    """Return the fix step: the same words whether the rows are sent now or said again."""
    import lean_record
    tries = lean_record.get(ctx.spec, "tries") or 0
    what = f"{len(rows)} to fix (tries used: {min(tries, TRIES)} of {TRIES})"
    return show.fix(ctx, rows, what, lean_record.get(ctx.spec, "choice"), min(tries, TRIES))


def send_back(ctx, rows):
    """Record that the builder is at work on rows, then return the step."""
    import lean_record
    write_atomic(show.at(ctx, "fix.mark"), show.stamp(show.at(ctx, "shown.md")))
    lean_record.put(ctx.spec, "step", "fix")
    return fix_step(ctx, rows)


def judge(ctx):
    """Have the facts taken and go where they lead; say "still checking" while the check is at work."""
    facts, state, note, seconds, said = lean_check.check(ctx)
    if facts is None:
        name, code = ("check-failed", 2) if state == "failed" else ("checking", 0)
        return show.step(name, show.again_line(ctx), code, note=note, seconds=seconds, said=said, run=ctx.run)
    code, text = follow(ctx, facts)
    return code, f"{note}\n{text}" if note else text


def follow(ctx, facts):
    """Go where the facts lead: a fix while tries are left, else the reader or the end."""
    import lean_facts
    import lean_record
    tries = lean_record.get(ctx.spec, "tries") or 0
    rows = lean_facts.blocking(facts, tries < TRIES)
    if rows and tries < TRIES:
        lean_record.put(ctx.spec, "tries", tries + 1)
        return send_back(ctx, rows)
    return end(ctx) if rows else read_or_end(ctx, facts)  # rows left without tries: no pull request, nothing to read


def read_or_end(ctx, facts):
    """Start the reader on a signal; look once more when the code changed after its look; else end."""
    import lean_reader
    import lean_record
    reader = lean_record.get(ctx.spec, "reader")
    if reader and reader["state"] == "asked":  # recorded, and broken off before the step was
        lean_record.put(ctx.spec, "step", "reader")
        return show.reader(ctx, reader["why"])
    changed = bool(reader) and reader["looks"] == 1 and facts["tree"] != reader["tree"]
    if reader and not changed:
        return end(ctx)
    points = lean_record.get(ctx.spec, "points")["points"]
    why = lean_reader.wanted(points, facts, ctx.settings, ctx.flags)
    why = why or ("the code changed after the look" if changed else "")
    if not why:
        return end(ctx)
    reply = show.at(ctx, "reader-reply.md")
    if os.path.exists(reply):
        os.replace(reply, show.at(ctx, "reader-reply.1.md"))
    if os.path.exists(show.at(ctx, "reader-reply.unread.md")):
        os.remove(show.at(ctx, "reader-reply.unread.md"))
    lean_record.put(ctx.spec, "reader", {"state": "asked", "why": why, "rows": reader["rows"] if changed else [],
                                         "tree": facts["tree"], "looks": 2 if changed else 1})
    lean_record.put(ctx.spec, "step", "reader")
    return show.reader(ctx, why)


def on_reader(ctx):
    """Take the reader's saved reply: blocking rows go to the builder once, then the facts are taken again."""
    import lean_reader
    import lean_record
    recorded(ctx)
    reader = lean_record.get(ctx.spec, "reader")
    path, unread = show.at(ctx, "reader-reply.md"), show.at(ctx, "reader-reply.unread.md")
    reply = show.read(path)
    if reply is None:
        return show.reader(ctx, reader["why"])
    taken = lean_reader.take(ctx, reply)
    if not taken["read"] and not os.path.exists(unread):  # asked for once more, then the run goes on
        os.replace(path, unread)
        return show.reader(ctx, reader["why"])
    if taken["read"]:
        reader = {**reader, "state": "read", "rows": taken["rows"]}
    else:  # the rows of an earlier look stay open
        reader = {**reader, "state": "not-read", "why": taken["why"]}
    lean_record.put(ctx.spec, "reader", reader)
    blocking = [show.said_by(row) for row in reader["rows"] if row["level"] == "BLOCK"]
    if taken["read"] and blocking and reader["looks"] == 1:
        lean_record.put(ctx.spec, "tries", (lean_record.get(ctx.spec, "tries") or 0) + 1)
        return send_back(ctx, blocking)
    return end(ctx)


def waiting_rows(ctx):
    """Return the rows the builder was sent and has not answered yet: the facts', else the reader's."""
    import lean_facts
    import lean_record
    rows = lean_facts.blocking(lean_record.get(ctx.spec, "facts"), True)
    reader = lean_record.get(ctx.spec, "reader") or {"rows": []}
    return rows or [show.said_by(row) for row in reader["rows"] if row["level"] == "BLOCK"]


def on_fix(ctx):
    """After the builder wrote shown.md again: take the facts. Before that, say the same fix step again."""
    held = recorded(ctx)
    body = show.read(show.at(ctx, "shown.md"))
    if body is None or show.stamp(show.at(ctx, "shown.md")) == show.read(show.at(ctx, "fix.mark")):
        return fix_step(ctx, waiting_rows(ctx))
    try:
        lean_points.parse_shown(body, held["points"])
    except lean_points.Wrong as wrong:
        return show.step("shown-wrong", show.again_line(ctx), 1, why=wrong, run=ctx.run)
    return judge(ctx)


def end(ctx):
    """Record that the run reached its end and say the end's first step."""
    import lean_record
    lean_record.put(ctx.spec, "step", "end")
    return on_end(ctx)


def on_end(ctx):
    """Commit, push, pull request, CI and done: the end's own program says each."""
    import lean_ship
    said, next_line = lean_ship.ship(ctx)
    return 0, f"{said.rstrip()}\nNEXT: {next_line or 'nothing: the run is over; say the words above to the person.'}"


STATES = {None: on_points, "points": on_points, "build": on_build, "fix": on_fix, "reader": on_reader, "end": on_end}


def rechoose(ctx, before):
    """Choose the builder again when the person named another model and nothing is built yet."""
    import lean_record
    changed = any(ctx.flags.get(name) != before.get(name) for name in ("model_write", "model_review"))
    if not changed or lean_record.get(ctx.spec, "step") != "build" or os.path.exists(show.at(ctx, "shown.md")):
        return None
    return choose(ctx, recorded(ctx))


def advance(ctx, before=None):
    """Return (exit code, the one printed step) for the run as it stands."""
    import lean_record
    try:
        again = rechoose(ctx, ctx.flags if before is None else before)
        return again or STATES[lean_record.get(ctx.spec, "step")](ctx)
    except Changed:
        return show.changed(ctx)
