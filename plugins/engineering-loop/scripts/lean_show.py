"""The printed steps of a lean run: a text of lean_steps/ with its tokens filled, the DO lines and one NEXT line."""
import contextlib
import hashlib
import json
import os

import interpreter
import lean_kept
import lean_open
import lean_points
import lean_said
import lean_setup
import lean_told
import loop_paths
import suite_clone
from loop_md import read_text, write_atomic

STEPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean_steps")
NOT_SET_UP = "Not set up for the loop; nothing was started."
CHANGE = "To change this: edit `__PATH__`, or start with `--model-write <name>` or `--specs <folder>`."
CUT = "cut.said"  # in the run folder: where the branch was cut from, then the lines on what is not in it


def text(name, **tokens):
    """Return a step's text with each __TOKEN__ filled."""
    body = read_text(os.path.join(STEPS, name + ".txt"))
    for key, value in tokens.items():
        body = body.replace(f"__{key.upper()}__", str(value))
    return body.strip("\n")


def again_line(ctx):
    """Return the NEXT line that asks for the step after this one."""
    return lean_open.q("next", ctx.feature)


def step(name, next_line, code=0, **tokens):
    """Return (exit code, the printed step): what happened, the DO lines and one NEXT line."""
    return code, f"{text(name, **tokens)}\nNEXT: {next_line}"


def ordered(said):
    """Return a helper's order as DO lines, with no NEXT line of its own."""
    lines = [line for line in said.strip().splitlines() if not line.startswith("NEXT:")]
    body = "\n".join(lines)
    return body if body.startswith("DO") else "DO: " + body


def at(ctx, name):
    """Return a file of the run folder."""
    return lean_open.shown(ctx.run, name)


def read(path):
    """Return a file's text, or None when there is none."""
    return read_text(path) if os.path.isfile(path) else None


def digest(body):
    """Return the hash of a text."""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def stamp(path):
    """Return what changes when a file is written again, or '' when there is none."""
    return f"{os.stat(path).st_mtime_ns} {digest(read_text(path))}" if os.path.isfile(path) else ""


def points(ctx, code=0, name="points", **tokens):
    """Return the step that asks for points.md."""
    said = text("request-issue" if ctx.flags.get("issue") else "request-words", run=ctx.run)
    quiet = "\nDO: ask nothing; choices go under Assumed." if ctx.flags.get("no_questions") \
        else ""
    cut, _, left = (read(at(ctx, CUT)) or "").partition("\n")
    lean_told.owe(ctx, [line.replace("not in it.", f"not in this run's branch {ctx.branch}.")
                       for line in left.splitlines() if line.startswith("Your ")], wait=True)
    if lean_said.in_terminal():  # the program says it itself, before the work
        left = left.replace("DO: tell the person that first. If", "DO: the person is told that. If")
    return step(name, again_line(ctx), code, run=ctx.run, request=said, quiet=quiet, branch=ctx.branch, cut=cut,
                begun=lean_kept.begun(ctx.spec, ctx.flags.get("no_questions")),
                remote=lean_setup.no_remote(ctx.repo) + left.rstrip(), **tokens)


def changed(ctx):
    """Return the step that has the recorded points.md put back; the copy is written from the record, for a change
    made to one may have reached both."""
    import lean_record
    text = (lean_record.get(ctx.spec, "points") or {}).get("text")
    if text is not None and read(at(ctx, "points.kept.md")) != text:
        write_atomic(at(ctx, "points.kept.md"), text)
    words = " ".join(interpreter.path_word(at(ctx, name)) for name in ("points.kept.md", "points.md"))
    wish = lean_open.q("next", ctx.feature, "--wish")
    return step("changed", f"cp {words} && {again_line(ctx)}", 1, run=ctx.run, wish=wish)


def build(ctx, held, choice):
    """Return the step that has the builder build."""
    import lean_builder
    import onboard_card
    lines = onboard_card.again(ctx.repo, ctx.feature, loop_paths.locate(ctx.repo), ctx.default)
    # the setup card said it all, and the person answered it
    lines = [] if lean_said.after_card(ctx.repo, ctx.feature) else [lean_told.kept(line) for line in lines]
    now = [choice["why"], CHANGE.replace("__PATH__", lean_told.settings(ctx))]  # the end says who built as it was seen
    lean_told.owe(ctx, lines, now)
    now_keys = suite_clone.said(lean_told.settings(ctx), suite_clone.kept(ctx.settings))  # names only
    lines += now + now_keys
    lean_told.owe(ctx, now_keys)
    card = "" if lean_said.in_terminal() else "DO: tell the person these lines; ask nothing:\n" + "".join(
        f"  - {one}\n" for one in lines)  # in a terminal the gate's hook shows them
    return step("build", again_line(ctx), count=len(held["points"]), card=card,
                order=ordered(lean_builder.order(ctx, choice)))


def fix(ctx, rows, what, choice, tries):
    """Return the step that sends rows to the same builder."""
    import lean_builder
    import lean_record
    changed = (lean_record.get(ctx.spec, "facts") or {}).get("files", {}).get("changed", [])
    left = lean_kept.wanted(ctx.spec, ctx.run, ctx.repo, changed, rows)
    return step("fix", again_line(ctx), what=what, left=left,
                order=ordered(lean_builder.again(ctx, choice, rows, tries)))


def reader(ctx, asked, note=""):
    """Return the step that has one reader read the change, from the order kept when it was made."""
    return step("reader", again_line(ctx), note=note, why=asked["why"], order=ordered(asked["order"]))


def repair(ctx):
    """Return the mark of a repair made after the end was reached: {"sent", "pending"}, else {}."""
    try:
        return json.loads(read(at(ctx, "repair.json")) or "{}")
    except ValueError:
        return {}


def blocking_rows(rows):
    """Return the rows of a reader that block."""
    return [row for row in rows if row["level"] == "BLOCK"]


def waiting_rows(ctx):
    """Return the rows the builder was sent and has not answered yet: the facts', else the reader's."""
    import lean_facts
    import lean_kinds
    import lean_record
    facts = lean_record.get(ctx.spec, "facts")
    rows = lean_kinds.worth_sending(facts, lean_facts.blocking(facts, True))
    reader = lean_record.get(ctx.spec, "reader") or {"rows": []}
    return rows or [said_by(row) for row in blocking_rows(reader["rows"])]


def unsaid_limits(ctx, held):
    """Return the step that asks once for a limit the request may say and the program cannot be sure of, else None."""
    import lean_limits
    unsaid = [name for name in held["ask"] if name not in held["limits"]]
    if not unsaid or read(at(ctx, "limits.asked")) is not None:  # asked once: then the lead's reading stands
        return None
    write_atomic(at(ctx, "limits.asked"), unsaid[0])
    return points(ctx, 1, "points-limits", limits=unsaid[0], line=", ".join(unsaid))


def told(ctx, said):
    """Return the last words, the run over: its check stops and its own file in the loop's home goes."""
    import lean_check_stop
    with contextlib.suppress(Exception):  # the person's last words never depend on stopping the check
        lean_check_stop.stop(ctx)
    lean_kept.forget(ctx.spec)
    return said.rstrip()


def said_by(row):
    """Return a reader's row as one line for the builder."""
    return f"{row['file']}:{row['line']}: {row['says']} (input: {row['input']})"


def setup(repo, name, words, wishes=None, lost=""):
    """Return the step for a project with no setup: the card, or its lines the person's changes give, its one question
    and one command. Nothing is made or saved here. `lost`: said in place of the first line, for a run whose notes went
    away."""
    import onboard_card
    import onboard_card_seen
    import onboard_changes
    wishes = wishes or {}
    lines, command, unnamed, wrong = lean_setup.setup_offer(repo, name, wishes)
    if wrong:
        return step("setup-cannot", lean_open.q("next", name, *words, *onboard_changes.open_words(wishes, wrong)), 1,
                    why="; ".join(wrong.values()))
    notes = f"DO: first, the person's: {unnamed}\n" if unnamed else ""
    if not wishes:
        onboard_card_seen.mark()
    return step("setup-changed" if wishes else "setup", f"{command} && {lean_open.q('next', name, *words)}", 1,
                card=onboard_card.framed(lines), notes=notes, state=lost or NOT_SET_UP,
                again=lean_open.q("next", name, *words, *onboard_changes.words(wishes)))


def unasked(path, background):
    """Return the background sentences that read like a wish and were not asked about yet; keep in path that they
    were."""
    before = read_text(path).split("\n") if os.path.isfile(path) else []
    asks = [one for one in lean_points.wishful(background) if one not in before]
    if asks:
        write_atomic(path, "\n".join([*before, *asks]))
    return asks
