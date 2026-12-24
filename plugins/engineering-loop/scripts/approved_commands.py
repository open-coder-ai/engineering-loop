"""The settings file's command lines are part of what the person approves with a quick brief.

`brief` shows them and notes what it showed; the person's `approve` records that in the loop's home; a stage that
runs commands stops when the file's lines are no longer those, showing old and new, until the person approves again.
"""
import os

import agent_seal
import quick_context as context
import quick_record
from loop_md import clean_text, stop
from onboard_rules import settings_commands

KEY = "commands"
LABELS = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check",
          "Rule tests")
SETTINGS = "engineering-loop.md"


def now(settings):
    """Return {label: its commands} of the settings file as it is."""
    found = {label: settings_commands(settings, (label,)) for label in LABELS}
    return {label: commands for label, commands in found.items() if commands}


def held(spec_dir):
    """Return what was shown and approved for the spec folder."""
    return agent_seal.held(spec_dir).get(KEY, {})


def note(spec_dir, **changes):
    """Write into the record."""
    agent_seal.update(spec_dir, lambda record: record.setdefault(KEY, {}).update(changes))


def settings_of(spec_dir):
    """Return the settings file of a spec folder no `brief` has shown: the nearest one above it."""
    folder = os.path.abspath(spec_dir)
    for _ in range(3):
        folder = os.path.dirname(folder)
        if os.path.isfile(os.path.join(folder, SETTINGS)):
            break
    return os.path.join(folder, SETTINGS)


def quoted(commands):
    """Return commands as a person reads them."""
    return ", ".join(f"`{clean_text(one)}`" for one in commands) or "none"


def show(ctx):
    """Print the commands the loop runs unattended, and note that these were shown."""
    current = now(ctx.settings)
    print("## Commands the loop runs without asking", *(f"- {label}: {quoted(commands)}"
                                                        for label, commands in current.items()), sep="\n")
    note(ctx.spec, settings=ctx.settings, shown=current)


def approve_brief(path, who, words=None, names=None):
    """The person's approval of a quick brief, with the command lines as they were shown; return the exit code."""
    record = held(path)
    settings = record.get("settings") or settings_of(path)
    current = now(settings)
    if record.get("shown", current) != current:
        print("REFUSED: the settings file's commands changed since they were shown; run brief again")
        return 1
    code = quick_record.approve(path, who, words, names)
    if not code:
        note(path, settings=settings, shown=current, approved=current)
    return code


def require(ctx):
    """Stop when the commands a stage would run are not the approved ones."""
    current, approved = now(ctx.settings), held(ctx.spec).get("approved", {})
    if current == approved:
        return
    note(ctx.spec, settings=ctx.settings, shown=current)
    changed = [f"- {label}: approved {quoted(approved.get(label, []))}; now {quoted(current.get(label, []))}"
               for label in LABELS if approved.get(label) != current.get(label)]
    approve = context.command("check_backlog.py", "approve", context.path_word(ctx.spec), "--by", "[name]")
    stop("REFUSED: the settings file's command lines are not ones the person approved, so none was run.\n"
         + "\n".join(changed) + "\nShow the person both. To take the new ones, run on its own (their Allow is the "
         f"approval):\n{approve}\nElse put the approved lines back in {context.shown_path(ctx.settings)}.")
