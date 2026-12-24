"""The points step of a lean run: read points.md, ask once what needs asking, record it and choose who builds."""
import lean_kept
import lean_limits
import lean_points
import lean_show as show
import lean_wish
from loop_md import write_atomic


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
    hers = lean_kept.plain(set(held["files"]) & lean_kept.changed_still(ctx.spec, ctx.repo))
    if hers and ctx.flags.get("no_questions"):
        return show.step("theirs", show.again_line(ctx), 1, files=", ".join(f"`{name}`" for name in hers))
    if asks := show.unasked(show.at(ctx, "background.asked"), held["background"]):
        named = "\n".join(f"  \"{one[:160]}\"" for one in asks[:3])
        return show.step("background-asks", show.again_line(ctx), 1, sentences=named)
    return show.unsaid_limits(ctx, held)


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
    lean_record.put(ctx.spec, "points", {**held, "sha256": show.digest(body)})
    return choose(ctx, held)
