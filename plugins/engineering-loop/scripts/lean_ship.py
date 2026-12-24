"""Push, pull request, CI and done of a lean run. step(ctx) does the program's part and prints one step.

The lead runs the printed push and gh lines itself, where the guard reads them. Called again, a step that was not run
is printed again.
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
from lean_end_facts import HERE, fill, no_pull_request
from loop_md import read_text, write_atomic

ROUNDS, REGISTER_SECONDS = 3, 60


def word(path):
    """Return a path as one shell word, with forward slashes."""
    return shlex.quote(path.replace("\\", "/"))


def next_line():
    """Return the command that asks for the next step."""
    return interpreter.script_command(os.path.join(HERE, "lean_step.py").replace("\\", "/"), "next")


def show(happened, *do):
    """Print one step: what happened, the lines to run or follow, and the call after them."""
    print("\n".join([happened, *(f"DO: {line}" for line in do), f"NEXT: {next_line()}"]))


def put(ctx, **values):
    """Add to the record of the pull request."""
    import lean_record  # here: the record loads the gate's own modules
    lean_record.put(ctx.spec, "pr", {**(lean_end.held(ctx, "pr") or {}), **values})


def commit_specs(ctx, path):
    """Commit the run summary in the specs repo and push it when it can; say so when it cannot."""
    specs = os.path.dirname(path)
    while specs != os.path.dirname(specs) and not os.path.isdir(os.path.join(specs, ".git")):
        specs = os.path.dirname(specs)
    git = ["git", "-C", specs]
    if not os.path.isdir(os.path.join(specs, ".git")) or os.path.samefile(specs, ctx.repo):
        return
    ask.process(ctx, [*git, "add", "--", path])
    if not ask.process(ctx, [*git, "status", "--porcelain", "--", path]).stdout.strip():
        return
    message = loop_paths.subject("notes", project=os.path.basename(os.path.dirname(ctx.spec)), feature=ctx.feature,
                                 what="run summary")
    if ask.process(ctx, [*git, "commit", "-q", "-s", "-m", message, "--", path]).returncode:
        print("The specs repo refused the run summary's commit.")
    elif ask.process(ctx, [*git, "remote"]).stdout.strip() and ask.process(ctx, [*git, "push", "-q"]).returncode:
        print("The specs repo refused the push; pull there with --no-rebase and push again.")


def done(ctx, ci):
    """Write the run summary and print the last words, whole."""
    if ci != (lean_end.held(ctx, "pr") or {}).get("ci"):
        put(ctx, ci=ci)
    said = lean_end.last_words(ctx, ci)
    path = os.path.join(ctx.spec, "run-summary.md")
    text = f"# Run summary: {ctx.feature}\n\n{said}\n"
    if not os.path.isfile(path) or read_text(path) != text:
        write_atomic(path, text)
        commit_specs(ctx, path)
    print(f"The run is over. Never merge.\nDO: tell the person this, whole and as it is:\n\n{said}")
    return 0


def commit(ctx, names):
    """Print the commit of the change's files."""
    files = " ".join(shlex.quote(name) for name in names)
    show("The change is checked and not committed yet.",
         f"git add -- {files} && git commit -s -m '{lean_end.title(ctx)}'")
    return 0


def publish(ctx, pull, written):
    """Write the body file and print the line that opens or updates the pull request with exactly that file."""
    path = os.path.join(ctx.run, "pr-body.md")
    if not os.path.isfile(path) or written not in read_text(path):
        write_atomic(path, lean_end.body(ctx))
    title = lean_end.title(ctx)
    held = gate_pr_text.findings(["--title", title, "--body-file", path], ctx.repo, "")
    if held:
        print(held[0])
        return 1
    opening = f"gh pr edit {pull['number']}" if pull else "gh pr create"
    show("Pushed. The pull request's text is written from what was checked.",
         f"{opening} --title '{title}' --body-file {word(path)}",
         "If the repository has a pull request template, put its headings above the checked result in that file first "
         "(Edit); leave the result as it is.")
    return 0


def no_checks_expected(ctx):
    """Say whether the project has no CI to wait for."""
    text = read_text(ctx.settings) if os.path.isfile(ctx.settings) else ""
    named = re.search(r"(?m)^-\s*CI:\s*(.*)$", text)
    value = named[1].split("<!--")[0].strip().strip("`") if named else ""
    return value in ("", "none") and not os.path.isdir(os.path.join(ctx.repo, ".github"))


def watch(ctx, number, happened):
    """Print the wait for the checks."""
    show(happened, f"in the background (30 minutes at most): gh pr checks {number} --watch --interval 60")
    return 0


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
        return watch(ctx, number, f"The checks of pull request #{number} are running.")
    if state == "none":
        seen = held.get("none") or {}
        if seen.get("head") == at and time.time() - seen.get("at", 0) >= REGISTER_SECONDS:
            return done(ctx, "unknown")
        if seen.get("head") != at:
            put(ctx, none={"head": at, "at": time.time()})
        return watch(ctx, number, "No check has reported yet; wait a minute before the next call.")
    failed = held.get("failed") or []
    if at not in failed:
        if len(failed) >= ROUNDS:
            return done(ctx, "failed")
        failed = [*failed, at]
        put(ctx, failed=failed)
    show(f"A check failed (repair {failed.index(at) + 1} of {ROUNDS}).",
         f"read it: gh pr checks {number} ; gh run view [run id] --log-failed",
         "have the same builder fix only that, then run the tests it names; change no test to make it pass")
    return 0


def step(ctx):
    """Do the next part of shipping and print one step. 0 printed, 1 refused, 2 could not check."""
    facts = lean_end.held(ctx, "facts")
    if not facts:
        print(fill("no_facts"))
        return 2
    try:
        if names := ask.uncommitted(ctx, facts):
            if not facts.get("secrets"):
                return commit(ctx, names)
        if no_pull_request(facts) or not ask.remote(ctx):
            return done(ctx, "not-run")
        if moved := ask.behind(ctx):
            show(f"The default branch moved by {moved} commit(s); it is merged in first, never rebased.",
                 f"git merge origin/{ctx.default}", "on a conflict, stop and ask the person")
            return 0
        if not ask.pushed(ctx):
            show("Committed.", f"git push -u origin {ctx.branch}")
            return 0
        pull = ask.open_pull(ctx)
        written = lean_end.block(facts, lean_end.held(ctx, "choice"), lean_end.held(ctx, "reader"))
        if not pull or written not in (pull.get("body") or "").replace("\r\n", "\n"):
            return publish(ctx, pull, written)
        if (lean_end.held(ctx, "pr") or {}).get("number") != pull["number"]:
            put(ctx, number=pull["number"], url=pull.get("url") or "")
        return checks(ctx, pull)
    except ask.CannotAsk as error:
        print(f"Could not check: {error}. Nothing was changed.\nNEXT: {next_line()}")
        return 2
