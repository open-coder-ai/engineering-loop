"""What the points step asks the lead about once before the points stand; after that the lead's reading holds."""
import lean_limits
import lean_points
import lean_show as show
from loop_md import write_atomic


def once(ctx, held):
    """Return the step that asks again, else None: a background sentence that reads like a wish, or a limit the
    request's words name and the `Limits:` line does not."""
    if asks := lean_points.unasked(show.at(ctx, "background.asked"), held["background"]):
        named = "\n".join(f"  \"{one[:160]}\"" for one in asks[:3])
        return show.step("background-asks", show.again_line(ctx), 1, sentences=named)
    unsaid = [name for name in lean_limits.said(held["request"]) if name not in held["limits"]]
    if unsaid and show.read(show.at(ctx, "limits.asked")) is None:
        write_atomic(show.at(ctx, "limits.asked"), unsaid[0])
        return show.points(ctx, 1, "points-limits", limits=unsaid[0], line=", ".join(unsaid))
    return None
