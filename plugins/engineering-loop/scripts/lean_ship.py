"""Commit, push, pull request, CI and done of a lean run: ship(ctx) returns (what to say, the next call or "").

The lead runs the printed git and gh lines itself, where the guard reads them. Called again, a step that was not run
is said again.
"""
import os
import re
import shlex
import time
import unicodedata

import gate_pr_text
import interpreter
import lean_end
import lean_end_git as ask
import lean_kept
import lean_limits
import lean_moved
import lean_open
import loop_paths
from gate_base import CannotCheck
from lean_end_facts import HERE, fill, no_pull_request, scrub, unrun_words
from lean_facts_tree import only_built
from lean_ship_said import keep_own, push, put, settled, unmade, with_theirs
from loop_md import clean_text, read_text, write_atomic

ROUNDS, REGISTER_SECONDS = 3, 60


class CannotShip(CannotCheck):
    """Nothing could be checked: the next step is unknown, so none is given (exit 2)."""


def word(path):
    """Return a path as one shell word, with forward slashes."""
    return shlex.quote(path.replace("\\", "/"))


def again(ctx):
    """Return the command that asks for the next step."""
    return interpreter.script_command(os.path.join(HERE, "lean_step.py").replace("\\", "/"), "next", ctx.feature)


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
    text = f"# Run summary: {ctx.feature}\n\n{scrub(said)}\n"  # may be pushed: no path of this computer
    if not os.path.isfile(path) or read_text(path) != text:
        write_atomic(path, text)
        notes = commit_specs(ctx, path)
    return fill("step_done", notes=notes, words=said), ""


def commit(ctx, names):
    """Return the commit of the change's files and of nothing else, from whatever folder it is run in."""
    top = f"git -C {word(ctx.repo)}" + (" --literal-pathspecs" if any(set("*?[") & set(name) for name in names) else "")
    held = set(ask.git(ctx, "ls-files", "-z").split("\0"))
    there = [name for name in names if os.path.lexists(os.path.join(ctx.repo, name)) or name in held]
    add = f"{top} add -- {' '.join(map(shlex.quote, there))} && " if there else ""
    files = " ".join(map(shlex.quote, names))
    facts = lean_end.held(ctx, "facts") or {}
    live = ask.barred(ctx.spec, facts, lean_end.held(ctx, "reader"))  # said before the person's work is committed
    slots = {"line": f"{add}{top} commit -s -m '{lean_end.title(ctx)}' -- {files}", "unrun": unrun_words(facts),
             "open": fill("step_open", rows="".join(f"\n  - {row}" for row in live)) if live else ""}
    if ask.head(ctx) in ((lean_end.held(ctx, "pr") or {}).get("ours") or []) and not ask.pushed(ctx):
        return fill("step_commit_left", names=lean_kept.some(names), **slots), again(ctx)
    return fill("step_commit", **slots), again(ctx)


def publish(ctx, pull, written):
    """Write the body file and return the line that opens or updates the pull request with exactly that file.

    A pull request that is there keeps every word outside the program's own block."""
    path = os.path.join(ctx.run, "pr-body.md")
    closed = (lean_end.held(ctx, "pr") or {}).get("closed")
    note = fill("closed_before", n=closed["number"]) if closed else ""
    theirs = (pull or {}).get("body") or ""
    if theirs:
        write_atomic(path, with_theirs(theirs, written))
    elif not os.path.isfile(path) or written not in (text := read_text(path)) or note not in text:
        write_atomic(path, lean_end.body(ctx) + (f"{note}\n" if note else ""))
    title = lean_end.title(ctx)
    held = gate_pr_text.findings(["--title", title, "--body-file", path], ctx.repo, "")
    if held and theirs:  # their words are never dropped to make ours pass
        write_atomic(path, written)
        after = f"nothing until the person has updated the text; after that: {again(ctx)}"
        return fill("step_body_kept", why=held[0], path=word(path)), after
    if held:
        return held[0], again(ctx)
    if getattr(ctx, "refused", False):  # the line was run and did not go through; gh shows the state it left
        put(ctx, refused="pull")
        return done(ctx, "not-run")
    opening = f"gh pr edit {pull['number']}" if pull else "gh pr create"
    marks = (lean_end.held(ctx, "pr") or {}).get("published") or []
    if (mark := written.split("\n", 1)[0]) not in marks:
        put(ctx, published=[*marks, mark])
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
    at = ask.head(ctx)
    try:
        state, names = ask.checks(ctx, number)
    except ask.GhFailed as error:
        put(ctx, unread=str(error))
        return done(ctx, "unread")
    held = lean_end.held(ctx, "pr") or {}
    if state == "passed":
        put(ctx, reported=names)
        return done(ctx, "passed")
    if state == "pending":
        return watch(ctx, number, "running")
    if state in ("none", "skipped", "partly"):  # more may still report: a workflow takes a while to show
        seen = held.get("none") or {}
        if seen.get("head") == at and time.time() - seen.get("at", 0) >= REGISTER_SECONDS:
            put(ctx, reported=names)
            return done(ctx, "unknown" if state == "none" else state)
        if seen.get("head") != at:
            put(ctx, none={"head": at, "at": time.time()})
        return watch(ctx, number, "unreported" if state == "none" else "reported_some")
    failed = held.get("failed") or []
    if at not in failed:
        if len(failed) >= ROUNDS:
            return done(ctx, "failed")
        failed = [*failed, at]
        put(ctx, failed=failed, waited=0)
    elif (waited := held.get("waited", 0) + 1) > 1:  # said twice for this commit: the repair changed nothing
        return done(ctx, "failed")
    else:
        put(ctx, waited=waited)
    return fill("step_fix", round=failed.index(at) + 1, rounds=ROUNDS, n=number), again(ctx)


def breaks(name):
    """Say whether a name holds a line break or another control character, which no printed step may carry."""
    return any(unicodedata.category(char) in ("Cc", "Zl", "Zp") for char in name)


def ship(ctx):
    """Return (what to say with its DO lines, the next call), the call "" when the run is over."""
    facts = lean_end.held(ctx, "facts")
    if not facts:
        raise CannotShip(fill("no_facts"))
    broken = [name for name in (facts.get("files") or {}).get("changed") or [] if breaks(name)]
    if broken:
        raise CannotShip(fill("cannot_name", names=", ".join(clean_text(name) for name in broken[:5])))
    try:
        try:
            return steps(ctx, facts)
        except ask.GhFailed as error:
            return without_gh(ctx, error)
    except ask.CannotAsk as error:
        raise CannotShip(fill("cannot_ask", why=error)) from error


def without_gh(ctx, error):
    """End with the checked result when gh is not there or does not answer: the pull request is one line of it."""
    put(ctx, gh=str(error))
    path = os.path.join(ctx.run, "pr-body.md")  # the text for whoever opens the pull request by hand
    block = lean_end.block(lean_end.held(ctx, "facts"), lean_end.seen(ctx.spec, lean_end.held(ctx, "choice")),
                           lean_end.held(ctx, "reader"))
    if not os.path.isfile(path) or block not in read_text(path):
        write_atomic(path, lean_end.body(ctx))
    return done(ctx, "not-run")


def steps(ctx, facts):
    """Return the next step of a run whose facts name its files."""
    keep_own(ctx)
    if any((lean_end.held(ctx, "pr") or {}).get(name) for name in ("gh", "refused")):
        put(ctx, gh="", refused="")  # what the last call met is asked again
    if ended := settled(ctx, facts, again(ctx)):  # a merge or a close by hand counts, a limit or not
        return ended
    limit = lean_limits.stop(ctx.spec)  # the first step the person said the run must not take
    names = ask.uncommitted(ctx, facts)
    if not names and not (facts.get("files") or {}).get("changed") and ask.unchanged(ctx):
        if lost := lean_moved.lost_commit(ctx):
            drop = lean_open.q("drop", ctx.feature)
            return fill("step_commit_gone", sha=lost[:12], branch=ctx.branch, drop=drop), again(ctx)
        put(ctx, over=facts.get("tree"))
        built = only_built(ctx.repo, ctx.run)
        return (fill("step_only_built", names=lean_end.listed(built)) if built else fill("step_nothing")), ""
    if names and not facts.get("secrets") and limit != "no commit":
        return unmade(ctx, facts, names, commit(ctx, names))
    if limit in ("no commit", "no push") or no_pull_request(facts) or not ask.origin(ctx):
        return done(ctx, "not-run")
    moved = ask.behind(ctx)
    if not names and lean_moved.in_default(ctx, facts):
        put(ctx, over=facts.get("tree"))
        return fill("step_in_default", default=f"origin/{ctx.default}"), ""
    if said := lean_moved.apart(ctx):
        return said, again(ctx)
    if moved:
        return fill("step_merge", n=moved, line=f"git merge origin/{ctx.default}"), again(ctx)
    if not ask.pushed(ctx):
        if getattr(ctx, "refused", False):
            put(ctx, refused="push")
            return done(ctx, "not-run")
        return push(ctx, facts), again(ctx)
    if limit:
        return done(ctx, "not-run")
    pull = ask.open_pull(ctx)
    reader = lean_end.held(ctx, "reader")
    if not pull and ask.barred(ctx.spec, facts, reader):
        return done(ctx, "not-run")
    written = lean_end.block(facts, lean_end.seen(ctx.spec, lean_end.held(ctx, "choice")), reader)
    if not pull or written not in (pull.get("body") or "").replace("\r\n", "\n"):
        return publish(ctx, pull, written)
    if (lean_end.held(ctx, "pr") or {}).get("number") != pull["number"]:
        put(ctx, number=pull["number"], url=pull.get("url") or "")
    return checks(ctx, pull)
