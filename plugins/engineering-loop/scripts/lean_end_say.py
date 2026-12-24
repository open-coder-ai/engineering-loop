"""The stop hook's look at the lead's last message on a lean run: told once, never on anything it cannot read."""
import os
import re

import project_rules_state as state

LOOP_HEAD = re.compile(r"^ref: refs/heads/loop/([a-z0-9]+(?:-[a-z0-9]+)*)\s*\Z")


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
        found = LOOP_HEAD.match(handle.read())
    return (folder, found[1]) if found else None


def check(event):
    """Return the reason to hold this stop once, or ''."""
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
    path = state.place("rules-sessions", "lean " + event["session_id"])
    record = state.load(path)
    if spec in record.get("told", []):
        return ""
    facts = lean_record.get(spec, "facts")
    if not facts:
        return ""
    import lean_end
    import lean_end_claims
    from lean_end_facts import fill
    written = lean_end.block(facts, lean_record.get(spec, "choice"), lean_record.get(spec, "reader"))
    words = "\n".join(written.splitlines()[1:-1]).replace("**", "")
    # the program's own lines, a reader's words among them, are never held against the lead who repeats them
    own = [*lean_end.own_lines(facts), *written.splitlines(), *words.splitlines()]
    why = lean_end_claims.refused(message, facts, own)
    if not why:
        return ""
    state.save(path, {"told": [*record.get("told", []), spec]})  # saved first: unsaved, it is never held
    return fill("say_more", why="\n".join(f"- {line}" for line in why), words=words)
