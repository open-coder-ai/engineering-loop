"""Stored git settings for the project branch rule: the ones a rebase reads from a config file, and the refusal of
a `git config` write of a setting that can change which ref a command writes.

gate_project_config judges the -c forms. A setting written to a config file beforehand is read here: state_of keeps
sequence.editor, core.editor, rebase.instructionFormat, pull.rebase and branch.<name>.rebase (State.stored), and a
rebase, or a pull that may rebase, is refused where one of them can add an `update-ref` line to the todo list: a
stored rebase.instructionFormat on any rebase, a stored editor other than `true` or `:` on an interactive one. A
stored alias is resolved by loop_gate before the rule reads the command; an include is followed by git itself when
state_of asks for a setting; the files in a stored core.hooksPath folder are the hooks rule's; a stored url.* names
another repository, never another branch. Every one of them is refused when an agent writes it (config_write).
"""
import re

import gate_config
from gate_project_config import EDITORS, FALSE, IDLE_EDITORS, MOVING, settings
from gate_project_names import Unread

SECTIONS = re.compile(r"^(?:remote|url|include|includeif|alias|branch|push|rebase|core|init|sequence|extensions)"
                      r"(?:\..*)?\Z", re.I | re.S)
PLACES = re.compile(r"^(?:core\.worktree|core\.bare|extensions\.refstorage)\Z", re.I)  # where git keeps its refs
INTERACTIVE = ("interactive", "i")
WRITE = ("git config {what} changes a setting that decides which ref a later command writes (remotes, upstreams, "
         "url.*, include.*, alias.*, push.default, rebase.updateRefs, rebase.instructionFormat, core.hooksPath, "
         "init.templateDir, an editor a rebase hands its todo list, core.worktree, core.bare, "
         "extensions.refStorage): where a project branch (project/*) moves only "
         "through `project_step.py run`, only a person changes it.")


def kept(found, state, options=()):
    """Return how a stored setting may move a project branch in a rebase or a pull that may rebase, else None."""
    names = {name for name, _ in found.options}
    if found.key not in ("rebase", "pull") or names & {"abort", "quit", "show-current-patch"}:
        return None
    given = {name.lower(): value for name, value in settings(options)}
    stored = dict(state.stored) if state.stored is not None else None
    asked = [value for name, value in found.options if name == "rebase"]  # git pull takes the last one given
    if found.key == "rebase":
        rebases, interactive = True, bool(names & {"interactive", "edit-todo"})
    elif "no-rebase" in names or asked and asked[-1] in FALSE:
        return None
    elif asked:
        rebases, interactive = True, asked[-1] in INTERACTIVE
    else:
        if stored is None:
            raise Unread("the stored pull.rebase, which says whether git pull rebases")
        modes = [value for name, value in {**stored, **given}.items()
                 if name == "pull.rebase" or name.startswith("branch.") and name.endswith(".rebase")]
        rebases = any(value.lower() not in FALSE for value in modes)
        interactive = any(value.lower() in INTERACTIVE for value in modes)
    if not rebases:
        return None
    if stored is None:
        raise Unread("the stored editor and rebase.instructionFormat, which a rebase reads")
    if "rebase.instructionformat" in stored:
        return "with a stored rebase.instructionFormat, which may add an update-ref line to the rebase's todo list"
    sequence = given.get("sequence.editor", stored.get("sequence.editor"))
    editor = sequence if sequence is not None else given.get("core.editor", stored.get("core.editor"))
    if interactive and editor is not None and editor.strip() not in IDLE_EDITORS:
        return f"with the stored editor {editor}, which may add an update-ref line to the rebase's todo list"
    return None


def config_write(args, other_file):
    """Return the refusal for a git config command that writes (sets, adds, replaces, unsets, edits, renames or
    removes a section of) a setting that can redirect a ref write; other_file says it writes a file that is not one
    of the repo's own, the person's or the system's config files, which git never reads as settings."""
    parsed = gate_config.parse(args)
    if not gate_config.writes(parsed) or other_file(parsed):
        return []
    if parsed.action == "edit":
        return [WRITE.format(what="--edit")]
    name = parsed.names[0] if parsed.names else ""
    if parsed.action in ("rename-section", "remove-section"):
        return [WRITE.format(what=f"{parsed.action} {name}")] if SECTIONS.match(name) else []
    value = parsed.names[1] if len(parsed.names) > 1 and parsed.action in (None, "set") else None
    idle = EDITORS.match(name) and (value is None or value.strip() in IDLE_EDITORS)  # unset, or one that runs nothing
    moves = MOVING.match(name) or PLACES.match(name) or EDITORS.match(name) and not idle
    return [WRITE.format(what=name)] if moves else []
