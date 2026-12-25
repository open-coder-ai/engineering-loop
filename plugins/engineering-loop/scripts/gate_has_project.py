"""Whether a repo has a project, and loading the code only the project add-on needs.

The gate asks this on every call, so it needs none of the add-on. Where a repo has a project and the add-on's files are
not installed, the call is refused (AddOnMissing): a missing module never lets a call through.
"""
import importlib
import os
import re
import sys

import gate_layout2
import gate_records
import loop_paths
import records_place

MISSING = ("{need}, and the project add-on of engineering-loop is not installed ({name}.py is missing): install the "
           "full engineering-loop plugin, or ask a person.")
FOLDER_PARTS = ("folder_", "verify_folder", "gate_snapshot")


# What each script took from an add-on module and still answers to by name (tests and add-on scripts ask).
REEXPORTS = {
    "check_backlog": {
        "check_backlog_text": (
            "EMPTY FIELDS HIDDEN ID_FORMS after_of budget_bad budget_minus folder_of goals_of is_empty item_hours "
            "link_findings parse_feature parse_items preflight_field preflight_value read_features repeat_count shown "
            "words "
        ),
        "check_backlog_command": (
            "BARE COMMAND_FORMAT COMMAND_PREFIX INTERPRETER LAUNCHER OTHER_INTERPRETERS SHELLS TOOL_NAMES WRAPPERS "
            "command_findings prefix_problem "
        ),
        "check_backlog_mock": (
            "DESIGN_DIR MOCK_ADDRESS MOCK_BARRED MOCK_COMMENT MOCK_IMAGE_ATTRS MOCK_IMAGE_TAGS MockScan css_problems "
            "design_text mock_problems screen_sections through_link "
        ),
        "check_backlog_amend": (
            "AMENDMENTS AMEND_BLOCK AMEND_FIELDS AMEND_PLACEHOLDERS AMEND_RULE amendment_findings block_findings "
        ),
        "check_backlog_budget": (
            "UNSAFE budget_count budget_findings budget_named budget_note budget_problems budget_runs budget_tokens "
            "settings_lines "
        ),
        "check_backlog_consistency": (
            "consistency_findings "
        ),
    },
    "check_backlog_scope": {
        "check_backlog_text": (
            "folder_of shown "
        ),
    },
    "check_tests_locked": {
        "check_tests_locked_project": (
            "ITEM STATUS driver_entries earlier_items merge_item merged_specs project_add project_sync record_lock "
            "save_project_lock "
        ),
        "check_tests_locked_snapshot": (
            "FolderHistory LOCK_LABEL folder_history folder_lock_path folder_no_project folder_setup lock_snapshot "
            "locks_gone refuse_gone "
        ),
    },
    "check_tests_locked_lock": {
        "check_tests_locked_snapshot": (
            "folder_lock_path folder_no_project folder_setup lock_snapshot refuse_gone "
        ),
    },
    "check_tests_locked_verify": {
        "check_tests_locked_project": (
            "driver_entries earlier_items "
        ),
        "check_tests_locked_snapshot": (
            "folder_history folder_no_project folder_setup "
        ),
    },
}


MODULES = {"check_backlog": {"links": "check_backlog_links"}}  # a module the script held under its own name


class AddOnMissing(Exception):
    """The project add-on is needed and a file of it is not there."""


def _one_sentence(kind, error, trace, before=sys.excepthook):
    """End a script that met a missing add-on file with its one sentence and exit 2, not with a traceback."""
    if not isinstance(error, AddOnMissing):
        before(kind, error, trace)
        return
    sys.stdout.flush()
    print(f"error: {error}", file=sys.stderr, flush=True)
    os._exit(2)  # an excepthook cannot set the exit code; everything is unwound and flushed here


sys.excepthook = _one_sentence  # every script that can meet AddOnMissing has imported this module


def load(name):
    """Import a module of the project add-on at the point a project needs it."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as error:
        folder = error.name.startswith(FOLDER_PARTS)
        need = "This folder is in folder mode" if folder else "This repo has a project"
        raise AddOnMissing(MISSING.format(need=need, name=error.name)) from error


FOLDER_MARKER = ".engineering-loop-verify-folder"  # in a folder-mode copy: the token prepare recorded


def folder_copy(checkout):
    """Say whether a folder claims to be a folder-mode copy: it holds prepare's marker and no .git entry (prepare
    refuses a snapshot that holds one). A git checkout, even one that commits a file of the marker's name, is decided
    here without reading the folder-mode record, so a corrupt record cannot reach git mode."""
    marker = os.path.join(checkout, FOLDER_MARKER)
    return os.path.isfile(marker) and not os.path.islink(marker) and not os.path.lexists(os.path.join(checkout, ".git"))


class Part:
    """A module of the add-on, imported when something first reads from it."""

    def __init__(self, module):
        self.module = module

    def __getattr__(self, name):
        return getattr(load(self.module), name)


def parts(*modules):
    """Return a Part for each module."""
    return tuple(Part(module) for module in modules)


def reexports(script):
    """Return a module's __getattr__ for the names it took from the add-on."""
    def answer(name):
        if name in MODULES.get(script, {}):
            return load(MODULES[script][name])
        for module, held in REEXPORTS.get(script, {}).items():
            if name in held.split():
                return getattr(load(module), name)
        raise AttributeError(f"module {script!r} has no attribute {name!r}")
    return answer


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
    tops = (root, records_place.main_root(root))
    entries = [entry for name, entry in saved["projects"].items() if name == key or entry.get("root") in tops]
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
