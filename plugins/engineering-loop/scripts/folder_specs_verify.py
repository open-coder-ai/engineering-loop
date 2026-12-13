"""The specs store's answers to the record check (FM-4d): what git's HEAD and log tell it, from a plain specs folder.

`committed` and `history_findings` answer None for a folder that is not in a recorded plain specs folder, so the git
path runs unchanged. Best-effort, as folder_specs.py is: a snapshot is taken when the driver publishes, so an approval
that was written and replaced between two snapshots is not in the history, and a person who can write the specs store
can write a past approval into it (the limit design section 5 states for approvals: writer of the folder).
"""
import os

import approval_chain
import folder_backend
import folder_lock
import folder_specs
import loop_paths
import project_folder


def committed(folder, relative):
    """Say whether the file on disk is the newest snapshot's file; None when folder is not a plain specs folder."""
    root = folder_specs.specs_root(folder)
    if root is None:
        return None
    path = os.path.join(folder, relative)
    try:
        kept = folder_specs.newest(root)[2].get(os.path.relpath(path, root).replace(os.sep, "/"))
        now = folder_specs.digest(path)
    except folder_lock.Refused:
        return False
    return kept is not None and now is not None and kept.get("sha256") == now


def held_contents(root, relative):
    """Return the approved content of each snapshot's copy of a file (the snapshots that hold it)."""
    state = folder_specs.store_of(root)
    if not os.path.exists(os.path.join(state, "log.jsonl")):
        return set()
    held = set()
    with folder_specs.refusing():
        for _, entry in project_folder.entries_of(state):
            info = project_folder.files_of(state, entry).get(relative)
            if info is not None:
                text = folder_backend.blob_bytes(state, relative, info, entry["n"]).decode("utf-8", "replace")
                held.add(approval_chain.content_of(text))
    return held


def history_findings(folder, entries):
    """Return the findings for earlier approvals no snapshot of the split's approval.json held; None for git.

    Raises folder_lock.Refused when the store cannot be read: the chain is then not checked, never passed.
    """
    root = folder_specs.specs_root(folder)
    if root is None:
        return None
    relative = os.path.relpath(os.path.join(folder, loop_paths.APPROVAL_FILE), root).replace(os.sep, "/")
    held = held_contents(root, relative)
    return [f"approvals: entry {one['n']} ({one['hash'][:12]}) is no approval the split's history holds."
            for one in entries[:-1] if one["hash"] not in held]
