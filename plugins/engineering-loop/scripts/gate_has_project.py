"""Whether a repo has a project, and loading the code that judges one: the project add-on.

The gate asks this on every call, so it needs none of the add-on. Where a repo has a project and the add-on's files are
not installed, the call is refused (AddOnMissing): a missing module never lets a call through.
"""
import importlib
import os
import re

import gate_layout2
import gate_records
import loop_paths

MISSING = ("This repo has a project, and the project add-on of engineering-loop is not installed ({name}.py is "
           "missing): install the full engineering-loop plugin, or ask a person.")


class AddOnMissing(Exception):
    """The project add-on is needed and a file of it is not there."""


def load(name):
    """Import a module of the project add-on at the point a project needs it."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        raise AddOnMissing(MISSING.format(name=error.name)) from error


def project_mode(where, git):
    """Say whether a repo has a project: its specs folder holds project/approval.json or project/status.json, or
    the loop's home holds the driver's hash record or lock for it (gate_records.project_records), which stays when
    the specs files are removed, moved or checked out of the working tree. A file the gate cannot look at counts as
    there. Without any of them a branch named project/x is a branch like any other, and the rule judges nothing.
    Where the specs folder cannot be found, a project/ branch here, or on a remote as last fetched, counts instead
    (and so does a repo whose branches cannot be listed)."""
    try:
        base = loop_paths.locate(where, owners=False)["folder"]
        files = [os.path.join(base, "project", name) for name in ("approval.json", "status.json")]
        files += gate_layout2.project_files(base) + gate_layout2.split_records(base, loop_paths.home())
        return any(gate_records.present(path) for path in files + gate_records.project_records(base, loop_paths.home()))
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    listed = git(where, "for-each-ref", "--format=%(refname)", "refs/heads/project/", "refs/remotes/", check=False)
    return listed is None or any(re.match(r"refs/(?:heads|remotes/[^/]+)/project/", line, re.I)
                                 for line in listed.splitlines())


def linked(root):
    """Say whether a repo has a project under any name its link is saved by: each specs repo the environment, the
    saved entries for this folder or this key and the saved default name, with each folder name those entries and
    the key give. loop_paths.py set replaces the entry, so the project is looked for before it runs."""
    try:
        saved, key = loop_paths.load(), loop_paths.project_key(root)
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        return True  # links the gate cannot read may hold one
    entries = [entry for name, entry in saved["projects"].items() if name == key or entry.get("root") == root]
    specs = [os.environ.get(loop_paths.ENV_SPECS), saved.get("default"), *(entry.get("specs") for entry in entries)]
    names = [os.path.basename(key), *(entry.get("name") for entry in entries)]
    home = loop_paths.home()
    for path in dict.fromkeys(os.path.realpath(os.path.expanduser(str(value))) for value in specs if value):
        for name in dict.fromkeys(str(name) for name in names if name):
            base = os.path.join(path, name)
            files = [os.path.join(base, "project", name) for name in ("approval.json", "status.json")]
            files += gate_layout2.project_files(base) + gate_layout2.split_records(base, home)
            if any(gate_records.present(file) for file in files + gate_records.project_records(base, home)):
                return True
    return False
