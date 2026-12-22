"""What a call outside a git repo is told when no folder was ever recorded for folder mode; else folder_context answers.

A folder is in folder mode only through the record `loop_paths.py set --folder` writes in the loop's home, so without
that file there is nothing for folder mode to say, and its code need not be installed. Every function takes the
loop_paths module as `lp`, as folder_context's do, so this file imports nothing from it (loop_paths imports this one).
"""
import os
import sys

import interpreter
from loop_paths_say import Later

NOT_FOLDER = " is not inside a git repository, and folder mode is not set for it"


def set_hint():
    """Return the command that records a folder for folder mode."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_paths.py")
    return interpreter.script_command(script, "set --folder <folder> --specs-folder <specs>")


def context(lp):
    """Return folder_context when a folder-mode record exists, else None."""
    if not os.path.exists(os.path.join(lp.home(), lp.FOLDER_MODE)):
        return None
    import gate_has_project  # here: it imports loop_paths, which imports this module
    return gate_has_project.load("folder_context")


def locate(lp, repo, specs=None, owners=True):
    """Return the paths of a recorded folder-mode project; raise lp.NotSet when there is none."""
    found = context(lp)
    if found is None:
        full = os.path.abspath(repo)
        raise lp.NotSet(Later(lambda: f"{full}{NOT_FOLDER}; run: {set_hint()}"))
    return found.locate(lp, repo, specs, owners)


def set_specs(lp, args):
    """Answer `set --specs` outside git."""
    found = context(lp)
    if found is None:
        print(f"error: {os.path.abspath(args.repo)} is not inside a git repository", file=sys.stderr)
        return 2
    return found.set_specs(lp, args)


def hooks_absent(lp, repo):
    """Say whether repo is a recorded plain folder, which has no git hooks (folder_context prints the line)."""
    found = context(lp)
    return found is not None and found.hooks_absent(lp, repo)


def check_absent(lp, repo, event):
    """Answer `loop_gate.py check` in a recorded plain folder; None anywhere else."""
    found = context(lp)
    return None if found is None else found.check_absent(lp, repo, event)


def __getattr__(name):
    """Any other name is folder_context's, asked only where a folder-mode project was located."""
    import gate_has_project
    return getattr(gate_has_project.load("folder_context"), name)
