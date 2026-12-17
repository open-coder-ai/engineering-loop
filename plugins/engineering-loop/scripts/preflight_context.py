"""Preflight's context: the clone, the project folder and its files that the checks read."""
import os
import subprocess

import check_backlog
import folder_context
import loop_paths
from loop_md import split_command
from preflight_base import CouldNot, read
from preflight_ci import latest_run
from preflight_rules import requires_checks


def build_context(args, words):
    """Return what the checks read: the clone, the project folder and its files; raise CouldNot if they are missing."""
    try:
        root = loop_paths.production_root(args.repo) or folder_context.top(loop_paths, args.repo)
    except (OSError, subprocess.SubprocessError) as error:
        raise CouldNot(f"git could not run: {error}") from error
    if root is None:
        raise CouldNot(f"{os.path.abspath(args.repo)} is not inside a git repository; run this in the production repo")
    if words:
        path = words[0]
    else:
        try:
            paths = loop_paths.resolve(root, args.specs)
        except loop_paths.NotSet as error:
            raise CouldNot(str(error)) from error
        path = split_folder(paths) if paths.get("layout") == 2 else os.path.join(paths["folder"], "project")
    split = os.path.isfile(os.path.join(path, loop_paths.SPLIT_FILE))
    folder = os.path.abspath(path if split else check_backlog.folder_of(path))
    pre = read(os.path.join(folder, "preflight.md"))
    if pre is None:
        raise CouldNot(f"cannot read {os.path.join(folder, 'preflight.md')}; name the split folder in full, "
                       "[specs repo]/[project]/[split], the folder the specs repo holds (a path is read from here)")
    return {"root": root, "folder": folder, "pre": pre, "gh": split_command(args.gh), "agent": args.agent,
            "folder_mode": loop_paths.production_root(root) is None,
            "agent_command": args.agent_command, "timeout": args.timeout, "rules": requires_checks,
            "ci_runs": latest_run,
            "settings": os.path.join(os.path.dirname(folder), check_backlog.SETTINGS),
            "run_settings": os.path.join(folder, check_backlog.SETTINGS) if split else None}


def split_folder(paths):
    """Return the one project split of a layout-2 project folder; raise CouldNot when there is none or several."""
    try:
        found = [name for name, folder in loop_paths.split_dirs(paths).items()
                 if loop_paths.split_kind(folder) == "project"]
    except loop_paths.NotSet as error:
        raise CouldNot(str(error)) from error
    if len(found) == 1:
        return loop_paths.split_dirs(paths)[found[0]]
    raise CouldNot(f"{paths['folder']} holds {len(found)} project splits ({', '.join(found) or 'none'}); name the "
                   "one to check: preflight.py check <split folder>")
