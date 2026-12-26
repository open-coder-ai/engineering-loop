"""Where a lean run's work stands when no pull request is opened, and what a person can do by hand."""
import os
import shlex

import interpreter
from lean_end_facts import HERE, fill
from loop_md import read_text, write_atomic


def stands(ctx, facts):
    """Return, after the branch's name, what git says of it: not all committed, pushed, not pushed, not known."""
    import lean_end_git
    words = fill("uncommitted") if lean_end_git.uncommitted(ctx, facts) else ""
    if not lean_end_git.origin(ctx):
        return words
    try:
        held = lean_end_git.holds(ctx)
    except lean_end_git.CannotAsk:
        held = None
    return words + fill({True: "pushed", False: "not_pushed", None: "push_unknown"}[held])


def opening(ctx, title):
    """Return the line that opens the pull request by hand, with the checked result as its text."""
    body_file = os.path.join(ctx.run, "pr-body.md").replace("\\", "/")
    return f"gh pr create --head {ctx.branch} --title '{title(ctx)}' --body-file {shlex.quote(body_file)}"


def refused_lines(ctx, facts, pull, title):
    """Return the end's lines when a printed line did not go through or gh could not be asked; else []."""
    import lean_end_git
    stopped, why = pull.get("refused"), pull.get("gh")
    number = pull.get("number")
    named = pull.get("url") or f"#{number}"
    here = fill("on_branch", branch=ctx.branch, state=stands(ctx, facts))
    if stopped == "push" and not lean_end_git.pushed(ctx):
        return [here, fill("push_refused", branch=ctx.branch)]
    if why and (number or pull.get("published")):
        return [here, fill("gh_unknown", pr=f" {named}" if number else "", why=why)]
    if why:
        return [here, fill("gh_no_pr", why=why, line=opening(ctx, title))]
    if stopped == "pull":
        return [here, fill("edit_refused", url=named) if number else fill("create_refused", line=opening(ctx, title))]
    return []


def accepting(ctx, facts):
    """Return how a person accepts the findings still open: their own command, one a finding."""
    import lean_record
    if not hasattr(lean_record, "open_rows"):
        return ""
    ids_ = [ident for ident, _ in lean_record.open_rows(ctx.spec, facts.get("tree"))]
    script = os.path.join(HERE, "lean_record.py").replace("\\", "/")
    line = interpreter.script_command(script, "accept-row", shlex.quote(ctx.spec.replace("\\", "/")), "--row",
                                      ids_[0], "--reason", '"why"') if ids_ else ""
    others = fill("accept_others", ids=", ".join(ids_[1:])) if ids_[1:] else ""
    return fill("accept", line=line, others=others) if line else ""


def keep_body(ctx):
    """Write the pull request's text for whoever opens it by hand, unless the file already holds the checked block."""
    import lean_end  # here: lean_end imports this module
    path = os.path.join(ctx.run, "pr-body.md")
    block = lean_end.block(lean_end.held(ctx, "facts"), lean_end.seen(ctx.spec, lean_end.held(ctx, "choice")),
                           lean_end.held(ctx, "reader"))
    if not os.path.isfile(path) or block not in read_text(path):
        write_atomic(path, lean_end.body(ctx))


def cannot_ship(ctx, error):
    """Return (2, the step that could not check), the checked result before it; "Could not check" stands once."""
    import lean_show  # here: the steps load lean_end, which imports this module
    why = error.removeprefix("Could not check: ").rstrip(".")
    code, said = lean_show.step("cannot-ship", lean_show.again_line(ctx), 2, why=why)
    return code, checked_first(ctx) + said


def checked_first(ctx):
    """Return the checked result to stand before "could not check", or '' when there is none."""
    import lean_end  # here: lean_end imports this module
    import lean_record
    facts = lean_record.get(ctx.spec, "facts")
    if not facts:
        return ""
    choice = lean_end.seen(ctx.spec, lean_record.get(ctx.spec, "choice"))
    block = lean_end.block(facts, choice, lean_record.get(ctx.spec, "reader"))
    lines = "\n".join(block.splitlines()[1:-1]).replace("**", "")
    return f"DO: tell the person this first, whole:\n{lines}\n\n"
