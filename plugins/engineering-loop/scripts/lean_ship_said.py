"""What the end of a lean run says beside its own steps: a commit that did not happen, commits no printed line made,
and a pull request a person merged or closed or added words to."""
import re
import lean_end
import lean_end_git as ask
from lean_end_facts import fill, unrun_words

TRIES = 3
BLOCK = re.compile(r"(?ms)^<!-- checked result (\w*) -->\n.*?^<!-- end of checked result \1 -->")


def with_theirs(theirs, written):
    """Return a pull request's text with the program's own block made new and every other word of it as it was."""
    theirs, written = theirs.replace("\r\n", "\n"), written.rstrip("\n")
    if not BLOCK.search(theirs):
        return f"{written}\n\n{theirs}"
    first = BLOCK.sub(lambda found: "\0", theirs, count=1)
    return BLOCK.sub("", first).replace("\0", written)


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
        put(ctx, commit={**on, "title": lean_end.title(ctx), "files": sorted(names), "tries": 0})
        return ordered
    status = ask.git(ctx, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    if any(entry[1] != " " and entry[3:] in names for entry in status.split("\0") if entry):
        return ordered
    tries = held["tries"] + 1
    put(ctx, commit={**held, "tries": tries % TRIES})
    if tries >= TRIES:
        after = f"nothing until the person has answered; after that: {following}"
        return fill("step_unmade_stop", unrun=unrun_words(facts)), after
    return fill("step_unmade", line=said.split("\nDO: ", 1)[1]), following


def keep_own(ctx):
    """Remember the commit a printed line made, so that only the others are named before the push."""
    held = lean_end.held(ctx, "pr") or {}
    if (made := ask.made_by(ctx, held.get("commit") or {})) and made not in (ours := held.get("ours") or []):
        put(ctx, ours=[*ours, made])


def push(ctx, facts):
    """Return the push step; before it, once and by itself, the question about commits no printed line made.

    A commit that changes exactly the change's files is the run's own, as a builder's is; one that changes no
    file brings nothing to ask about."""
    held = lean_end.held(ctx, "pr") or {}
    ours, changed = held.get("ours") or [], sorted((facts.get("files") or {}).get("changed") or [])
    other = [(made, subject) for made, subject in ask.unpushed_commits(ctx)
             if made not in ours and ask.files_of(ctx, made) not in ([], changed)]
    if not other or held.get("asked") == [made for made, _ in other]:
        return fill("step_push", line=f"git push -u origin {ctx.branch}")
    put(ctx, asked=[made for made, _ in other])
    named = ", ".join(repr(subject[:70]) for _, subject in other[:3]) + (f" (and {len(other) - 3} more)"
                                                                         if len(other) > 3 else "")
    return fill("also_commits", names=named, sha=other[-1][0][:12], branch=ctx.branch, feature=ctx.feature)


def settled(ctx, facts, following):
    """Return the step for a pull request a person merged or closed, or None while the run may go on."""
    import lean_record  # here: the record loads the gate's own modules
    held = lean_end.held(ctx, "pr") or {}
    if not (held.get("published") or held.get("number")) or not ask.origin(ctx):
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
                                                          f"needs their words, then: {following} --wish")
    return None
