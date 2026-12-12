"""The status record's lock, hash and approval helpers, and the project lock's names."""
import contextlib
import os
import shutil

import loop_paths
from project_run_base import Refused, layout2, sha256


def split_folder(paths, name):
    """Return the folder of the project split a layout-2 command works on; no name, an unknown one or a single refuses.

    Nothing picks a split for the person: the driver of one split never reads or writes another's folder. A split
    whose split.md cannot be read refuses only a command that names it, and the other splits are still driven.
    """
    kinds, broken = {}, {}
    for found, folder in loop_paths.split_dirs(paths).items():
        try:
            kinds[found] = loop_paths.split_kind(folder)
        except loop_paths.NotSet as error:
            broken[found] = str(error)
    projects = sorted(found for found, kind in kinds.items() if kind == "project")
    if not name:
        raise Refused("this specs folder is laid out in splits: name the one to drive with --split "
                      f"({', '.join(projects) or 'it has no project split'})")
    if name in broken:
        raise Refused(broken[name])
    if name not in kinds:
        raise Refused(f"there is no split {name!r} in {paths['folder']} ({', '.join(projects) or 'none'})")
    if kinds[name] != "project":
        raise Refused(f"the split {name} is a single split: the driver runs project splits only "
                      f"({', '.join(projects) or 'none'})")
    return os.path.join(paths["folder"], name)


LOCK_NAME = "tests-lock.json"  # the project tests lock: recorded once the driver has committed it


def synced(ctx, status=None):
    """Return what guards one write of the status or the hash record: project_step's project lock and merge
    (ctx["sync"]) when steps run beside each other; nothing for the driver, which is the only writer."""
    hook = (ctx or {}).get("sync")
    return hook(ctx, status) if hook else contextlib.nullcontext()


def tracked(ctx):
    """Return (name, path) of each file whose hash the driver records: the status files and the project tests lock."""
    return [("status.json", ctx["status"]), ("status.md", ctx["status_md"]), (LOCK_NAME, lock_path(ctx))]


RECORD = "the driver's hash record"


def keep_changed(ctx, names):
    """Copy the changed files next to the session files, outside the specs repo; return where, as a sentence."""
    os.makedirs(ctx["sessions_dir"], exist_ok=True)
    paths = {**dict(tracked(ctx)), RECORD: ctx["state"]}
    for name in names:
        source = paths[name]
        with contextlib.suppress(OSError):
            shutil.copyfile(source, os.path.join(ctx["sessions_dir"], f"changed-{os.path.basename(source)}"))
    return f"the changed copy is in {ctx['sessions_dir']}"


def lock_path(ctx):
    """Return the path of the project tests lock, beside status.json."""
    return os.path.join(os.path.dirname(ctx["status"]), LOCK_NAME)


def approved_of(ctx, approval):
    """Return what a split or project approval holds: the approved content (layout 2), else the file's sha256.

    The content is the hash of the approved files, never of who approved or when: approving again with nothing
    changed leaves it as it was, so no run in flight stops for it. A file with no files map refuses.
    """
    if not layout2(ctx):
        return sha256(approval)
    try:
        return loop_paths.approved_content(approval)
    except loop_paths.NotSet as error:
        raise Refused(str(error))


def lock_folder(ctx, spec):
    """Return the folder that holds the project tests lock for an item's spec folder: the split, else project/."""
    return ctx["project_dir"] if layout2(ctx) else os.path.join(os.path.dirname(spec), "project")


ITEM_LOCKS = "item_locks"  # in the driver's hash record: each item's locked files and the first hash recorded
ABSENT = "absent"  # an item's verified tests lock: the item locked none
TEST_CHANGE = ("file", "reason", "approved_by", "from", "to")  # an agent-approved test change, as status.json keeps it


def spec_lock(spec):
    """Return the sha256 of an item's tests-lock.json, or ABSENT when it has none: what its delivery checks read."""
    return sha256(os.path.join(spec, "tests-lock.json")) or ABSENT
