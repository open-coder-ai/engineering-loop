"""Commit, push, pull request, CI and done of a lean run: ship(ctx) returns (what to say, the next call or "").

The lead runs the printed git and gh lines itself, where the guard reads them. Called again, a step that was not run
is said again.
"""
import os
import re
import shlex
import time

import gate_pr_text
import interpreter
import lean_end
import lean_end_git as ask
import loop_paths
from gate_base import CannotCheck
from lean_end_facts import HERE, fill, no_pull_request
from loop_md import read_text, write_atomic

ROUNDS, REGISTER_SECONDS, TRIES = 3, 60, 3


class CannotShip(CannotCheck):
    """Nothing could be checked: the next step is unknown, so none is given (exit 2)."""


def word(path):
    """Return a path as one shell word, with forward slashes."""
    return shlex.quote(path.replace("\\", "/"))


def again(ctx):
    """Return the command that asks for the next step."""
    return interpreter.script_command(os.path.join(HERE, "lean_step.py").replace("\\", "/"), "next", ctx.feature)


def put(ctx, **values):
    """Add to the record of the pull request."""
    import lean_record  # here: the record loads the gate's own modules
    lean_record.put(ctx.spec, "pr", {**(lean_end.held(ctx, "pr") or {}), **values})


def commit_specs(ctx, path):
    """Commit the run summary in the specs repo and push it when it can; return what to say when it cannot."""
    specs = os.path.dirname(path)
    while specs != os.path.dirname(specs) and not os.path.isdir(os.path.join(specs, ".git")):
        specs = os.path.dirname(specs)
    git = ["git", "-C", specs]
    if not os.path.isdir(os.path.join(specs, ".git")) or os.path.samefile(specs, ctx.repo):
        return ""
    ask.process(ctx, [*git, "add", "--", path])
    if not ask.process(ctx, [*git, "status", "--porcelain", "--", path]).stdout.strip():
        return ""
    message = loop_paths.subject("notes", project=os.path.basename(os.path.dirname(ctx.spec)), feature=ctx.feature,
                                 what="run summary")
    if ask.process(ctx, [*git, "commit", "-q", "-s", "-m", message, "--", path]).returncode:
        return fill("specs_commit")
    if ask.process(ctx, [*git, "remote"]).stdout.strip() and ask.process(ctx, [*git, "push", "-q"]).returncode:
        return fill("specs_push")
    return ""


def done(ctx, ci):
    """Write the run summary and return the last words, whole; record that the run is over, and on which tree."""
    over = (lean_end.held(ctx, "facts") or {}).get("tree")
    held = lean_end.held(ctx, "pr") or {}
    if (ci, over) != (held.get("ci"), held.get("over")):
        put(ctx, ci=ci, over=over)
    said = lean_end.last_words(ctx, ci)
    path, notes = os.path.join(ctx.spec, "run-summary.md"), ""
    text = f"# Run summary: {ctx.feature}\n\n{said}\n"
    if not os.path.isfile(path) or read_text(path) != text:
        write_atomic(path, text)
        notes = commit_specs(ctx, path)
    return fill("step_done", notes=notes, words=said), ""


def commit(ctx, names):
    """Return the commit of the change's files."""
    files = " ".join(shlex.quote(name) for name in names)
    line = f"git add -- {files} && git commit -s -m '{lean_end.title(ctx)}'"
    return fill("step_commit", line=line), again(ctx)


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
    written = lean_end.block(facts, lean_end.held(ctx, "choice"), lean_end.held(ctx, "reader"))
    mine = [row for row in found if row["number"] == held.get("number")
            or written in (row.get("body") or "").replace("\r\n", "\n")]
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


def publish(ctx, pull, written):
    """Write the body file and return the line that opens or updates the pull request with exactly that file."""
    path = os.path.join(ctx.run, "pr-body.md")
    closed = (lean_end.held(ctx, "pr") or {}).get("closed")
    note = fill("closed_before", n=closed["number"]) if closed else ""
    if not os.path.isfile(path) or written not in (text := read_text(path)) or note not in text:
        write_atomic(path, lean_end.body(ctx) + (f"{note}\n" if note else ""))
    title = lean_end.title(ctx)
    held = gate_pr_text.findings(["--title", title, "--body-file", path], ctx.repo, "")
    if held:
        return held[0], again(ctx)
    opening = f"gh pr edit {pull['number']}" if pull else "gh pr create"
    put(ctx, published=True)
    return fill("step_publish", line=f"{opening} --title '{title}' --body-file {word(path)}"), again(ctx)


def no_checks_expected(ctx):
    """Say whether the project has no CI to wait for."""
    text = read_text(ctx.settings) if os.path.isfile(ctx.settings) else ""
    named = re.search(r"(?m)^-\s*CI:\s*(.*)$", text)
    value = named[1].split("<!--")[0].strip().strip("`") if named else ""
    return value in ("", "none") and not os.path.isdir(os.path.join(ctx.repo, ".github"))


def watch(ctx, number, happened):
    """Return the wait for the checks."""
    return fill("step_watch", happened=fill(happened, n=number), n=number), again(ctx)


def checks(ctx, pull):
    """Read the checks: wait, one of at most three repairs, or the end."""
    number = pull["number"]
    if no_checks_expected(ctx):
        return done(ctx, "not-run")
    state, at = ask.checks(ctx, number), ask.head(ctx)
    held = lean_end.held(ctx, "pr") or {}
    if state == "passed":
        return done(ctx, "passed")
    if state == "pending":
        return watch(ctx, number, "running")
    if state == "none":
        seen = held.get("none") or {}
        if seen.get("head") == at and time.time() - seen.get("at", 0) >= REGISTER_SECONDS:
            return done(ctx, "unknown")
        if seen.get("head") != at:
            put(ctx, none={"head": at, "at": time.time()})
        return watch(ctx, number, "unreported")
    failed = held.get("failed") or []
    if at not in failed:
        if len(failed) >= ROUNDS:
            return done(ctx, "failed")
        failed = [*failed, at]
        put(ctx, failed=failed)
    return fill("step_fix", round=failed.index(at) + 1, rounds=ROUNDS, n=number), again(ctx)


def ship(ctx):
    """Return (what to say with its DO lines, the next call), the call "" when the run is over."""
    facts = lean_end.held(ctx, "facts")
    if not facts:
        raise CannotShip(fill("no_facts"))
    try:
        keep_own(ctx)
        if ended := settled(ctx, facts):
            return ended
        names = ask.uncommitted(ctx, facts)
        if not names and not (facts.get("files") or {}).get("changed") and ask.unchanged(ctx):
            put(ctx, over=facts.get("tree"))
            return fill("step_nothing"), ""
        if names and not facts.get("secrets"):
            return unmade(ctx, facts, names, commit(ctx, names))
        if no_pull_request(facts) or not ask.remote(ctx):
            return done(ctx, "not-run")
        if moved := ask.behind(ctx):
            return fill("step_merge", n=moved, line=f"git merge origin/{ctx.default}"), again(ctx)
        if not ask.pushed(ctx):
            return push(ctx)
        pull = ask.open_pull(ctx)
        reader = lean_end.held(ctx, "reader")
        if not pull and ask.barred(ctx.spec, facts, reader):
            return done(ctx, "not-run")
        written = lean_end.block(facts, lean_end.held(ctx, "choice"), reader)
        if not pull or written not in (pull.get("body") or "").replace("\r\n", "\n"):
            return publish(ctx, pull, written)
        if (lean_end.held(ctx, "pr") or {}).get("number") != pull["number"]:
            put(ctx, number=pull["number"], url=pull.get("url") or "")
        return checks(ctx, pull)
    except ask.CannotAsk as error:
        raise CannotShip(fill("cannot_gh", why=error)) from error
