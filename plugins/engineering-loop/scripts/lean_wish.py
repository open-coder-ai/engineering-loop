"""A new wish during a lean run: the points opened again, the person's words added, every changed point kept."""
import os
import re

import lean_points
import lean_show as show
from loop_md import write_atomic

# a sentence that only takes something back: no point can hold it
TAKES_BACK = re.compile(r"(?i)^\W*(?:no\b[,.!]|actually,? no\b|forget\b|never ?mind\b|scrap\b|cancel\b|skip\b|drop\b"
                        r"|leave (?:it|that|this) out\b|(?:please )?(?:do not|don't) (?:do|add|bother))")


def step(ctx, code=0):
    """Return the step that has the points written again."""
    said = show.text("wish-issue" if ctx.flags.get("issue") else "wish-words")
    return show.step("wish", show.again_line(ctx), code, run=ctx.run, request=said)


def pending(ctx, body):
    """Say whether the points are open for a new wish and points.md still stands as it did."""
    import lean_record
    return bool(lean_record.get(ctx.spec, "wishes")) and body == show.read(show.at(ctx, "points.kept.md"))


def closed_by_hand(ctx):
    """Say whether a finished run's pull request was closed, which lets a new wish open the run again; a merged one
    does not."""
    import lean_end
    import lean_ship_said
    ended = lean_ship_said.settled(ctx, lean_end.held(ctx, "facts") or {}, "")
    if not (ended and ended[1]):
        return False
    lean_ship_said.put(ctx, over=None)
    return True


def open_again(ctx):
    """Keep the points that stood, open the points step and return it. What was built stays."""
    import lean_record
    if (lean_record.get(ctx.spec, "pr") or {}).get("over") and not closed_by_hand(ctx):
        return show.step("wish-over", show.again_line(ctx), 1)
    if lean_record.get(ctx.spec, "step") in (None, "points"):
        return step(ctx) if lean_record.get(ctx.spec, "wishes") else show.points(ctx)
    lean_record.reopen(ctx.spec)
    for name in ("shown.md", "fix.mark", "repair.json", "limits.asked"):  # new points, said and asked anew
        if os.path.isfile(show.at(ctx, name)):
            os.replace(show.at(ctx, name), show.at(ctx, name + ".before"))
    return step(ctx)


def with_new_words(before, said, issue):
    """Return the request with the person's new words added; Wrong when the old words changed or none are new.

    An issue's points.md holds only the new words under `Request:`, the program holds the issue's.
    """
    old, new = lean_points.words(before), lean_points.words(said)
    if new[:len(old)] == old:
        whole = said
    else:
        whole = f"{before}\n\n{said}" if issue else ""
    if len(lean_points.words(whole)) <= len(old):
        raise lean_points.Wrong("keep the words under `Request:` as they were and add the person's new words below "
                                "them")
    return whole


def parsed(ctx, body):
    """Return points.md of a run with a new wish, its request the old words and the new."""
    import lean_record
    before = lean_record.get(ctx.spec, "wishes")[-1]["request"]
    held = lean_points.parse_points(body, "")
    held["request"] = with_new_words(before, held["request"], ctx.flags.get("issue"))
    return held


def lacking(ctx, held):
    """Return the demands that stand in no point; after a new wish, the new ones: an earlier one may have been changed
    or taken out.

    A sentence that takes something back needs no point, when a point was in fact changed or taken out: that is said.
    """
    import lean_record
    missed = lean_points.missing(held["request"], held["points"], held["background"])
    if not lean_record.get(ctx.spec, "wishes"):
        return missed
    last = lean_record.get(ctx.spec, "wishes")[-1]
    old = set(lean_points.demands(last["request"]))
    moved = any(row["how"] != "added" for row in changes([last["points"], held["points"]]))
    return [one for one in missed if one not in old and not (moved and TAKES_BACK.match(one))]


def accepted(ctx, held):
    """Keep an issue's request with the new words."""
    import lean_record
    if ctx.flags.get("issue") and lean_record.get(ctx.spec, "wishes"):
        write_atomic(show.at(ctx, "request.md"), held["request"] + "\n")


def plain(text):
    """Return a point's text as it is compared."""
    return re.sub(r"\s+", " ", text).strip().rstrip(".")


def changes(versions):
    """Return what happened to the points from each version to the next: {"how", "id", "before"}, each once."""
    found = []
    for old, new in zip(versions, versions[1:]):
        kept, held = {plain(point["text"]) for point in new}, {plain(point["text"]) for point in old}
        fresh = {point["id"]: point for point in new if plain(point["text"]) not in held}
        for point in old:
            if plain(point["text"]) in kept:
                continue
            how = "changed" if fresh.pop(point["id"], None) else "dropped"
            found.append({"how": how, "id": point["id"], "before": point["text"]})
        found += [{"how": "added", "id": ident, "before": ""} for ident in fresh]
    return [row for at, row in enumerate(found) if row not in found[:at]]
