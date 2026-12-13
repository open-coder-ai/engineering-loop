"""Helpers moved unchanged out of project_run_folder.py (FM-4j), which stays under its line cap: the feature work
stores, the verify stamp check and the folder-mode cut. project_run_folder imports them by name, so its callers are
unchanged.
"""
import json
import os

import loop_paths
import verify_folder

WORK_STATE = "work-state"  # the snapshot stores of the feature work folders: <loop home>/work-state/<project>/<feature>


def work_state_of(ctx, feature):
    """Return the snapshot store of a feature's work folder."""
    return os.path.join(loop_paths.home(), WORK_STATE, ctx["project"], feature)


def forget_work(ctx, feature):
    """Remove a delivered feature's work folder, its folder-mode record and its snapshot store."""
    import project_step_work as work
    folder = work.work_folder(ctx, feature)
    real = os.path.realpath(folder)
    work.remove_work(folder)
    saved = loop_paths.folder_records()
    if saved.pop(real, None) is not None:
        loop_paths.write_atomic(os.path.join(loop_paths.home(), loop_paths.FOLDER_MODE),
                                json.dumps(saved, indent=2, sort_keys=True) + "\n")
    loop_paths.rmtree(work_state_of(ctx, feature), ignore_errors=True)


def stamped(spec, manifest):
    """Say whether the spec's verify.md 'Snapshot verified:' line stamps the manifest."""
    try:
        with open(os.path.join(spec, "verify.md"), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return False
    line = next((row for row in text.splitlines() if "Snapshot verified:" in row), "")
    found = verify_folder.SNAPSHOT_LINE.search(line)
    return bool(found and found.group(2) == manifest)


def cut_origin(tree):
    """A folder-mode copy has no remote to cut: nothing is pointed away, and the copy holds no git folder."""
