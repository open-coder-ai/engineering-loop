"""Which step of a lean run is next: one function a state, chosen by a table from what the record holds."""
import json
import os

import lean_check
import lean_kept
import lean_points
import lean_show as show
import lean_wish
from loop_md import write_atomic

TRIES = 3


Changed = type("Changed", (Exception,), {"__doc__": "points.md was edited after the builder was chosen."})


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
    if lean_wish.pending(ctx, body):
        return lean_wish.step(ctx)
    again = bool(lean_record.get(ctx.spec, "wishes"))
    request = show.read(show.at(ctx, "request.md")) if ctx.flags.get("issue") else ""
    try:
        held = lean_wish.parsed(ctx, body) if again else lean_points.parse_points(body, request or "")
    except lean_points.Wrong as wrong:
        return show.points(ctx, 1, "points-wrong", why=wrong)
    lacking = lean_wish.lacking(ctx, held) if again else lean_points.missing(
        held["request"], held["points"], held["background"])
    if lacking:
        named = "\n".join(f"  \"{one[:160]}\"" for one in lacking[:3])
        return show.step("missing", show.again_line(ctx), 1, count=len(lacking), sentences=named, run=ctx.run)
    if asks := lean_points.unasked(show.at(ctx, "background.asked"), held["background"]):
        named = "\n".join(f"  \"{one[:160]}\"" for one in asks[:3])
        return show.step("background-asks", show.again_line(ctx), 1, sentences=named)
    if again:
        lean_wish.accepted(ctx, held)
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
    lean_kept.unstage(ctx.spec, ctx.run, ctx.repo)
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
    mark = show.repair(ctx)
    if mark:  # after the end, the rounds are the CI repairs' own
        rows = lean_facts.blocking(facts, mark["sent"] < TRIES)
        write_atomic(show.at(ctx, "repair.json"), json.dumps({"sent": mark["sent"] + bool(rows), "pending": False}))
        if rows and mark["sent"] < TRIES:
            return send_back(ctx, rows)
        return end(ctx) if rows else read_or_end(ctx, facts)
    tries = lean_record.get(ctx.spec, "tries") or 0
    rows = lean_facts.blocking(facts, tries < TRIES)
    if rows and tries < TRIES:
        lean_record.put(ctx.spec, "tries", tries + 1)
        return send_back(ctx, rows)
    return end(ctx) if rows else read_or_end(ctx, facts)  # rows left without tries: no pull request, nothing to read


def order_reader(ctx, reader, rows):
    """Have the reader ordered and keep the order, so that saying the step again changes nothing."""
    import lean_reader
    import lean_record
    reader = {**reader, "state": "asked", "order": lean_reader.order(ctx, reader["why"], rows), "unseen": False}
    lean_record.put(ctx.spec, "reader", reader)
    lean_record.put(ctx.spec, "step", "reader")
    return show.reader(ctx, reader)


def read_or_end(ctx, facts):
    """Start the reader on a signal; look once more when the code changed after its look; else end."""
    import lean_reader
    import lean_record
    reader = lean_record.get(ctx.spec, "reader")
    if reader and reader["state"] == "asked":  # recorded, and broken off before the step was
        lean_record.put(ctx.spec, "step", "reader")
        return show.reader(ctx, reader)
    changed = bool(reader) and reader["looks"] == 1 and facts["tree"] != reader["tree"]
    if reader and not changed:
        return end(ctx)
    why = lean_reader.wanted(lean_record.get(ctx.spec, "points"), facts, ctx.settings, ctx.flags)
    why = why or ("the code changed after the look" if changed else "")
    if not why:
        return end(ctx)
    rows = show.blocking_rows(reader["rows"]) if changed else []
    return order_reader(ctx, {"why": why, "rows": rows, "tree": facts["tree"], "looks": 2 if changed else 1}, rows)


def on_reader(ctx):
    """Take what the hook kept of the reader: blocking rows go to the builder once, then the facts are taken again."""
    import lean_reader
    import lean_record
    recorded(ctx)
    reader = lean_record.get(ctx.spec, "reader")
    if not lean_reader.received(ctx):
        if not reader["unseen"]:  # said once more, then the run goes on
            lean_record.put(ctx.spec, "reader", {**reader, "unseen": True})
            return show.reader(ctx, reader, "No reply was seen.\n")
        taken = {"read": False, "why": "no reply of the reader was seen", "rows": []}
    else:
        taken = lean_reader.take(ctx)
        if not taken["read"] and not reader.get("again"):  # one new order
            return order_reader(ctx, {**reader, "again": True}, show.blocking_rows(reader["rows"]))
    if taken["read"]:
        reader = {**reader, "state": "read", "rows": taken["rows"]}
    else:  # the rows of an earlier look stay open
        reader = {**reader, "state": "not-read", "why": taken["why"]}
    lean_record.put(ctx.spec, "reader", reader)
    blocking = [show.said_by(row) for row in show.blocking_rows(reader["rows"])]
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
    return rows or [show.said_by(row) for row in show.blocking_rows(reader["rows"])]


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


def ship(ctx):
    """Commit, push, pull request, CI and done: the end's own program says each."""
    import lean_ship
    try:
        said, next_line = lean_ship.ship(ctx)
    except lean_ship.CannotShip as why:
        return show.step("cannot-ship", show.again_line(ctx), 2, why=why)
    if not next_line:  # the run is over
        import lean_record
        committed = (lean_record.get(ctx.spec, "facts") or {}).get("files", {}).get("changed", [])
        said = said.rstrip() + lean_kept.told(ctx.spec, ctx.run, ctx.repo, committed)
    return 0, f"{said}\nNEXT: {next_line or 'nothing: the run is over; say the words above to the person.'}"


def end(ctx):
    """Record that the run reached its end and say the end's first step."""
    import lean_record
    lean_record.put(ctx.spec, "step", "end")
    return ship(ctx)


def on_end(ctx):
    """Ship only the tree the facts are of: another one (a CI repair, a merge) is checked again first."""
    import lean_facts_tree
    import lean_record
    mark = show.repair(ctx)
    facts = lean_record.get(ctx.spec, "facts")
    if not mark.get("pending") and lean_facts_tree.tree_id(ctx.repo, ctx.run) == facts["tree"]:
        return ship(ctx)
    write_atomic(show.at(ctx, "repair.json"), json.dumps({"sent": mark.get("sent", 0), "pending": True}))
    return judge(ctx)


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
