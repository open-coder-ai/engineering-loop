"""The points step of a lean run: read points.md, ask once what needs asking, record it and choose who builds."""
import lean_kept
import lean_limits
import lean_points
import lean_show as show
import lean_wish
from loop_md import clean_text, write_atomic


def choose(ctx, held):
    """Ask who builds, record it and return the build step."""
    import lean_builder
    import lean_record
    who = lean_builder.session_model(ctx)
    choice = lean_builder.choose(held["points"], held["files"], held["touches"], ctx.settings, ctx.flags, who)
    lean_record.put(ctx.spec, "choice", choice)
    lean_record.put(ctx.spec, "tries", 0)
    lean_record.put(ctx.spec, "step", "build")
    return show.build(ctx, held, choice)


def asked(ctx, held):
    """Return the step that asks once more, else None: a background sentence that reads like a wish, or a limit the
    request says and the points do not; with --no-questions, stop where a file changed before the run is named."""
    if question := theirs_named(ctx):
        return question
    if asks := show.unasked(show.at(ctx, "background.asked"), held["background"]):
        named = "\n".join(f"  \"{one[:160]}\"" for one in asks[:3])
        return show.step("background-asks", show.again_line(ctx), 1, sentences=named)
    return show.unsaid_limits(ctx, held)


def theirs_named(ctx):
    """Return the step on named files that were there before the run and that the request does not name, else None.
    A person who can be asked is asked once; writing points.md again is the answer. With --no-questions a tracked file
    stops the run, and one git does not hold stays out and is said at the end."""
    before = lean_kept.names(ctx.spec, ctx.repo)
    found = lean_kept.plain(lean_kept.unsaid_of(ctx.run, lean_kept.named(ctx.run) & before))
    quiet = ctx.flags.get("no_questions")
    if quiet:
        found = [name for name in found if name in lean_kept.changed_still(ctx.spec, ctx.repo)]
    if not found:
        return None
    files = ", ".join(f"`{clean_text(name)}`" for name in found)
    if quiet:
        return show.step("theirs", show.again_line(ctx), 1, files=files)
    mark, body = show.at(ctx, "theirs.asked"), show.at(ctx, "points.md")
    asked_on, _, asked_for = (show.read(mark) or "").partition("\n")
    if asked_for != "\n".join(found) or asked_on == show.stamp(body):
        write_atomic(mark, show.stamp(body) + "\n" + "\n".join(found))
        return show.step("theirs-ask", show.again_line(ctx), 1, files=files, run=ctx.run)
    lean_kept.agree(ctx.spec, found)
    return None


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
    lean_limits.stand(ctx, held)
    lacking = lean_wish.lacking(ctx, held)
    if lacking:
        named = "\n".join(f"  \"{one[:160]}\"" for one in lacking[:3])
        return show.step("missing", show.again_line(ctx), 1, count=len(lacking), sentences=named, run=ctx.run)
    if question := asked(ctx, held):
        return question
    lean_wish.accepted(ctx, held)
    write_atomic(show.at(ctx, "points.kept.md"), body)
    lean_record.put(ctx.spec, "points", {**held, "sha256": show.digest(body), "text": body})
    return choose(ctx, held)


def once_more(ctx, facts):
    """Return the rows for old tests that expect something else, the first time these are seen; then a reader's."""
    names = "\n".join(row["test"] for row in facts.get("otherwise") or [])
    said = show.at(ctx, "otherwise.said")
    if not names or show.read(said) is not None:
        return []
    write_atomic(said, names)
    return [f"an old test expects something else now; if the request does not ask for that, put it back: {name}"
            for name in names.split("\n")]


def unnamed(ctx, facts):
    """Return the step that says, once for these files, which are left out because nobody named them, else None."""
    left = facts.get("left_as_is") or []
    said = show.at(ctx, "left.said")
    if not left or show.read(said) == "\n".join(left):
        return None
    write_atomic(said, "\n".join(left))
    return show.step("left", show.again_line(ctx), files=lean_kept.some(left))
