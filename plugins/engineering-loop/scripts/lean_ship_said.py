"""What the end of a lean run says beside its own steps: a commit that did not happen, commits no printed line made,
and a pull request a person merged or closed."""
import os

import interpreter
import lean_end
import lean_end_git as ask
from lean_end_facts import HERE, fill

TRIES = 3


def again(ctx):
    """Return the command that asks for the next step."""
    return interpreter.script_command(os.path.join(HERE, "lean_step.py").replace("\\", "/"), "next", ctx.feature)


def put(ctx, **values):
    """Add to the record of the pull request."""
    import lean_record  # here: the record loads the gate's own modules
    lean_record.put(ctx.spec, "pr", {**(lean_end.held(ctx, "pr") or {}), **values})


def unmade(ctx, facts, names, ordered):
    """Return the commit step, saying so when its line was run and no commit came of it.

    A line that was run leaves no named file unstaged; one that was not is said again as it was. After TRIES failed
    commits of the same tree the step stops for the person; the next call orders the commit anew.
    """
    said, following = ordered
    on = {"tree": facts.get("tree"), "head": ask.head(ctx)}
    held = (lean_end.held(ctx, "pr") or {}).get("commit") or {}
    if any(held.get(name) != value for name, value in on.items()):
        put(ctx, commit={**on, "title": lean_end.title(ctx), "tries": 0})
        return ordered
    status = ask.git(ctx, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    if any(entry[1] != " " and entry[3:] in names for entry in status.split("\0") if entry):
        return ordered
    tries = held["tries"] + 1
    put(ctx, commit={**held, "tries": tries % TRIES})
    if tries >= TRIES:
        return fill("step_unmade_stop"), f"nothing until the person has answered; after that: {following}"
    return fill("step_unmade", line=said.split("DO: ", 1)[1]), following


def keep_own(ctx):
    """Remember the commit a printed line made, so that only the others are named before the push."""
    held = lean_end.held(ctx, "pr") or {}
    if (made := ask.made_by(ctx, held.get("commit") or {})) and made not in (ours := held.get("ours") or []):
        put(ctx, ours=[*ours, made])


def push(ctx):
    """Return the push step, with the branch's commits that no printed line made named first."""
    ours = (lean_end.held(ctx, "pr") or {}).get("ours") or []
    other = [subject for made, subject in ask.unpushed_commits(ctx) if made not in ours]
    said = fill("step_push", line=f"git push -u origin {ctx.branch}")
    if other:
        named = ", ".join(repr(subject[:70]) for subject in other[:3]) + (f" (and {len(other) - 3} more)"
                                                                         if len(other) > 3 else "")
        said = f"{fill('also_commits', names=named)}\n{said}"
    return said, again(ctx)


def settled(ctx, facts):
    """Return the step for a pull request a person merged or closed, or None while the run may go on."""
    import lean_record  # here: the record loads the gate's own modules
    held = lean_end.held(ctx, "pr") or {}
    if not (held.get("published") or held.get("number")) or not ask.remote(ctx):
        return None
    found = ask.pulls(ctx)
    if ask.open_pull(ctx, found):
        return None
    marks = held.get("published") or []  # the first line of every block a step has had written to a pull request
    mine = [row for row in found if row["number"] == held.get("number")
            or any(mark in (row.get("body") or "") for mark in marks)]
    if merged := next((row for row in mine if row.get("state") == "MERGED"), None):
        put(ctx, over=facts.get("tree"), number=merged["number"], url=merged.get("url") or "")
        return fill("step_merged", n=merged["number"]), ""
    closed, wishes = held.get("closed") or {}, len(lean_record.get(ctx.spec, "wishes") or [])
    for row in mine:
        known = row["number"] == closed.get("number")
        if row.get("state") == "CLOSED" and not (known and wishes > closed["wishes"]):
            if not known:
                put(ctx, closed={"number": row["number"], "wishes": wishes})
            return fill("step_closed", n=row["number"]), ("nothing until the person has answered; a new pull request "
                                                          f"needs their words, then: {again(ctx)} --wish")
    return None
