"""The stop hook's look at the lead's last message on a lean run: each hold once, never on anything it cannot read.

Before the end, a message that says more than the facts is held. Once the run is over, so is one that does not name
what is open.
"""
import os
import re

import project_rules_state as state

HEAD = re.compile(r"ref: refs/heads/(\S+)\s*\Z")


def on_loop_branch(cwd):
    """Return (root, feature) when the folder's repository is on a loop branch, read without starting git."""
    folder = os.path.realpath(cwd)
    while not os.path.exists(os.path.join(folder, ".git")):
        if folder == os.path.dirname(folder):
            return None
        folder = os.path.dirname(folder)
    git = os.path.join(folder, ".git")
    if os.path.isfile(git):  # a linked worktree
        with open(git, encoding="utf-8") as handle:
            git = os.path.join(folder, handle.read().partition("gitdir:")[2].strip())
    with open(os.path.join(git, "HEAD"), encoding="utf-8") as handle:
        head = HEAD.match(handle.read())
    if not head:
        return None
    import loop_paths  # here: only a session on a branch pays for it
    found = loop_paths.FEATURE_BRANCH.match(head[1])
    return (folder, found[1]) if found else None


def check(event):
    """Return the reason to hold this stop, or ''."""
    message = event.get("last_assistant_message")
    if event.get("stop_hook_active") or not isinstance(message, str) or not event.get("session_id"):
        return ""
    on = on_loop_branch(event.get("cwd") or os.getcwd())
    if not on:
        return ""
    import lean_record  # here and below: only a session on a loop branch pays for these
    import loop_paths
    spec = loop_paths.feature_dir(loop_paths.locate(on[0]), on[1])
    if not spec or not lean_record.is_lean(spec):
        return ""
    facts = lean_record.get(spec, "facts")
    if not facts:
        return ""
    import lean_end_held
    path = state.place("rules-sessions", "lean " + event["session_id"])
    record = state.load(path)
    for kind, hold in (("named", lean_end_held.over), ("told", lean_end_held.too_much)):
        if spec not in record.get(kind, []) and (reason := hold(spec, facts, message)):
            kinds = ("named", "told") if kind == "named" else (kind,)  # the last words answer both
            state.save(path, {**record, **{one: [*record.get(one, []), spec] for one in kinds}})  # saved first
            return reason
    return ""
