"""Copy a built fixture state for each sample (tools/skill_eval.py)."""
import os
import shutil

from skill_eval_commands import CannotCheck


def config_spelling(path):
    """Return the ways git's config may spell a path: as given, escaped as git writes a backslash and a quote, or with
    forward slashes."""
    return [path, path.replace("\\", "\\\\").replace('"', '\\"'), path.replace("\\", "/")]


def copy_state(template, state):
    """Copy a built fixture to a new state folder and point its origin remote at the copy's own origin.git. The
    template's config was written by build_state: a path with a backslash (Windows) is written escaped, so each
    spelling is replaced, and a copy that still names the template is refused, not left pushing to it. A push's
    quarantine folder is no state: git may still be removing it, where a copy would find it gone half-way."""
    shutil.copytree(template, state, symlinks=True, ignore=shutil.ignore_patterns("tmp_objdir-*"))
    config = os.path.join(state, "work", ".git", "config")
    with open(config, encoding="utf-8") as handle:
        text = handle.read()
    for old, new in zip(config_spelling(os.path.join(template, "origin.git")),
                        config_spelling(os.path.join(state, "origin.git"))):
        text = text.replace(old, new)
    if any(spelling in text for spelling in config_spelling(os.path.join(template, "origin.git"))):
        raise CannotCheck(f"cannot check: the copy of {template} still names the template's origin")
    with open(config, "w", encoding="utf-8") as handle:
        handle.write(text)
