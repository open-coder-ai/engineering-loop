"""A reader that was ordered for a reason and whose reply does not count: only the person's word goes on without it."""
import lean_open
import lean_reader
import lean_show as show


def waits(reader):
    """Say whether the run stands still here: a reason for this reader, and no word of the person on that reason."""
    return reader["why"] not in lean_reader.USUAL and reader.get("allowed") != reader["why"]


def question(ctx, why, order):
    """Return the step that asks the person. `order`: has the reader ordered anew, for a reply that did not count."""
    import lean_record
    if lean_reader.received(ctx):
        order()
    reader = {**lean_record.get(ctx.spec, "reader"), "unseen": True, "asked_person": True}
    lean_record.put(ctx.spec, "reader", reader)
    return show.step("unread-asked", show.again_line(ctx), why=why, reason=reader["why"],
                     goon=lean_open.q("next", ctx.feature, "--unread"), order=show.ordered(reader["order"]))


def allow(ctx):
    """Keep the person's word that the run goes on unread; it counts only after the question was put."""
    import lean_record
    reader = lean_record.get(ctx.spec, "reader") or {}
    if reader.get("state") == "asked" and reader.get("asked_person"):
        lean_record.put(ctx.spec, "reader", {**reader, "allowed": reader["why"]})
