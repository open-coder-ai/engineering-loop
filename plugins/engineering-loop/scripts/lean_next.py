"""Which step of a lean run is next: one function a state, chosen by a table from what the record holds."""
import json
import os

import lean_check
import lean_kept
import lean_next_points
import lean_points
import lean_show as show
from lean_end_facts import timed_out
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
    mark = show.repair(ctx)  # after the end, the rounds are counted in the repair's own mark
    tries = mark["sent"] if mark else lean_record.get(ctx.spec, "tries") or 0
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
        return show.step(name, show.again_line(ctx), code, note=note, seconds=seconds, said=said, run=ctx.run,
                         repo=ctx.repo, branch=ctx.branch)
    code, text = follow(ctx, facts)
    return code, f"{note}\n{text}" if note else text


def follow(ctx, facts):
    """Go where the facts lead: a fix while tries are left, else the person's word, the reader or the end."""
    import lean_asked
    import lean_facts
    import lean_kinds
    import lean_record
    lean_asked.weigh(ctx, facts)
    mark = show.repair(ctx)
    if mark:  # after the end, the rounds are the CI repairs' own
        sent = TRIES if lean_kinds.hopeless(facts) else mark["sent"]
        rows = lean_kinds.worth_sending(facts, lean_facts.blocking(facts, sent < TRIES))
        again = bool(rows and sent < TRIES)
        write_atomic(show.at(ctx, "repair.json"), json.dumps({"sent": mark["sent"] + again, "pending": False}))
        if again:
            return send_back(ctx, rows)
        if facts["answers"] or facts.get("unasked"):
            return on_answer(ctx)
        return end(ctx) if rows else read_or_end(ctx, facts)
    tries = TRIES if lean_kinds.hopeless(facts) else lean_record.get(ctx.spec, "tries") or 0
    rows = lean_kinds.worth_sending(facts, lean_facts.blocking(facts, tries < TRIES))
    rows += lean_next_points.once_more(ctx, facts) if tries < TRIES else []
    if rows and tries < TRIES:
        lean_record.put(ctx.spec, "tries", tries + 1)
        return send_back(ctx, rows)
    if facts["answers"] or facts.get("unasked"):  # nothing is committed until the person says which
        return on_answer(ctx)
    said = unnamed(ctx, facts)  # rows left without tries: no pull request, nothing to read
    return said or (end(ctx) if rows else read_or_end(ctx, facts))


def on_answer(ctx):
    """Say the test that waits for the person, as often as asked: only a new wish goes on from here."""
    import lean_asked
    import lean_facts
    import lean_kinds
    import lean_record
    facts = lean_record.get(ctx.spec, "facts")
    return lean_asked.question(ctx, facts, lean_kinds.worth_sending(facts, lean_facts.blocking(facts, False)))


def unnamed(ctx, facts):
    """Return the step that says, once for these files, which are left out because nobody named them, else None."""
    left = facts.get("left_as_is") or []
    said = show.at(ctx, "left.said")
    if not left or show.read(said) == "\n".join(left):
        return None
    write_atomic(said, "\n".join(left))
    return show.step("left", show.again_line(ctx), files=lean_kept.some(left))


def order_reader(ctx, reader, rows):
    """Have the reader ordered and keep the order, so that saying the step again changes nothing."""
    import lean_reader
    import lean_record
    reader = {**reader, "state": "asked", "order": lean_reader.order(ctx, reader["why"], rows), "unseen": False}
    lean_record.put(ctx.spec, "reader", reader)
    lean_record.put(ctx.spec, "step", "reader")
    return show.reader(ctx, reader)


def read_or_end(ctx, facts):
    """Start the reader when one is wanted; look once more when the code changed after its look; else end."""
    import lean_reader
    import lean_record
    reader = lean_record.get(ctx.spec, "reader")
    if reader and reader["state"] == "asked":  # recorded, and broken off before the step was
        lean_record.put(ctx.spec, "step", "reader")
        return show.reader(ctx, reader)
    changed = bool(reader) and reader["looks"] == 1 and facts["tree"] != reader["tree"]
    if reader and not changed and reader["state"] != "earlier":
        return end(ctx)
    why = lean_reader.wanted(lean_record.get(ctx.spec, "points"), facts, ctx.settings, ctx.flags)
    why = why or ("the code changed after the look" if changed else "")
    if not why:
        return end(ctx)
    rows = show.blocking_rows(reader["rows"]) if changed else []
    asked = {"why": why, "rows": rows, "tree": facts["tree"], "looks": 2 if changed else 1}
    return order_reader(ctx, {**asked, "repaired": (reader or {}).get("repaired", [])}, rows)


def on_reader(ctx):
    """Take what the hook kept of the reader: blocking rows go to the builder once, then the facts are taken again."""
    import lean_reader
    import lean_record
    recorded(ctx)
    reader = lean_record.get(ctx.spec, "reader")
    if not lean_reader.received(ctx):
        if not reader["unseen"]:  # said once more, then the run goes on
            lean_record.put(ctx.spec, "reader", {**reader, "unseen": True})
            return show.reader(ctx, reader, lean_reader.note(ctx))
        taken = {"read": False, "why": lean_reader.unseen(ctx), "rows": []}
    else:
        taken = lean_reader.take(ctx)
        if not taken["read"] and not reader.get("again"):  # one new order
            return order_reader(ctx, {**reader, "again": True}, show.blocking_rows(reader["rows"]))
    if taken["read"]:
        import lean_end_who
        asked = reader["rows"] if reader["looks"] == 2 else []
        fixed = [*reader.get("repaired", []), *lean_end_who.gone(asked, taken["rows"])]
        reader = {**reader, "state": "read", "rows": taken["rows"], "repaired": fixed}
    else:  # the rows of an earlier look stay open
        reader = {**reader, "state": "not-read", "why": taken["why"]}
    lean_record.put(ctx.spec, "reader", reader)
    blocking = [show.said_by(row) for row in show.blocking_rows(reader["rows"])]
    if taken["read"] and blocking and reader["looks"] == 1:
        lean_record.put(ctx.spec, "tries", (lean_record.get(ctx.spec, "tries") or 0) + 1)
        return send_back(ctx, blocking)
    return end(ctx)


def on_fix(ctx):
    """After the builder wrote shown.md again: take the facts. Before that, say the same fix step again."""
    held = recorded(ctx)
    body = show.read(show.at(ctx, "shown.md"))
    if body is None or show.stamp(show.at(ctx, "shown.md")) == show.read(show.at(ctx, "fix.mark")):
        return fix_step(ctx, show.waiting_rows(ctx))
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
    except lean_ship.CannotShip as error:
        why = str(error).removeprefix("Could not check: ").rstrip(".")  # the step says both once
        code, said = show.step("cannot-ship", show.again_line(ctx), 2, why=why)
        return code, checked_first(ctx) + said
    said = said if next_line else show.told(ctx, said)  # the run is over
    over = "nothing: the run is over; say the words above to the person, and claim nothing else of the work."
    return 0, f"{said}\nNEXT: {next_line or over}"


def checked_first(ctx):
    """Return the checked result to stand before "could not check", or '' when there is none."""
    import lean_end
    import lean_record
    facts = lean_record.get(ctx.spec, "facts")
    if not facts:
        return ""
    choice = lean_end.seen(ctx.spec, lean_record.get(ctx.spec, "choice"))
    block = lean_end.block(facts, choice, lean_record.get(ctx.spec, "reader"))
    lines = "\n".join(block.splitlines()[1:-1]).replace("**", "")
    return f"DO: tell the person this first, whole:\n{lines}\n\n"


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
        over = (lean_record.get(ctx.spec, "pr") or {}).get("over") == facts["tree"]
        outside = facts.get("missing_package") or timed_out(facts) is not None  # what the person can set right
        if not (over and outside and os.path.isfile(show.at(ctx, "shown.md"))):
            return ship(ctx)
        os.utime(show.at(ctx, "shown.md"))  # asked again: a new check of the same tree
    write_atomic(show.at(ctx, "repair.json"), json.dumps({"sent": mark.get("sent", 0), "pending": True}))
    return judge(ctx)


on_points = lean_next_points.on_points
STATES = {None: on_points, "points": on_points, "build": on_build, "fix": on_fix, "reader": on_reader,
          "answer": on_answer, "end": on_end}


def rechoose(ctx, before):
    """Choose the builder again when the person named another model and nothing is built yet."""
    import lean_record
    changed = any(ctx.flags.get(name) != before.get(name) for name in ("model_write", "model_review"))
    if not changed or lean_record.get(ctx.spec, "step") != "build" or os.path.exists(show.at(ctx, "shown.md")):
        return None
    return lean_next_points.choose(ctx, recorded(ctx))


def advance(ctx, before=None):
    """Return (exit code, the one printed step) for the run as it stands."""
    import lean_record
    try:
        again = rechoose(ctx, ctx.flags if before is None else before)
        return again or STATES[lean_record.get(ctx.spec, "step")](ctx)
    except Changed:
        return show.changed(ctx)
