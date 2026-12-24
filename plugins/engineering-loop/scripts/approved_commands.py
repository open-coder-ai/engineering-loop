"""The settings file's command lines are part of what the person approves with a quick brief.

`brief` shows them and notes what it showed; the person's `approve` records that in the loop's home; a stage that
runs commands stops when the file's lines are no longer those (quick_context.require_commands), showing old and new,
until the person approves again. No quick stage module is imported here: check_backlog.py imports this one.
"""
import os

import agent_seal
import quick_record
from loop_md import clean_text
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


def approver(path, full):
    """Return what `approve` runs on this folder: nothing for a lean run, else the brief's or the spec's approval."""
    import lean_record  # here: the record loads the gate's own modules

    def lean(*_):
        print("REFUSED: this is a lean run: it has no brief to approve; `lean_step.py next` carries it on")
        return 1

    if lean_record.is_lean(path):
        return lean
    return approve_brief if quick_record.is_brief(path) else full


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
