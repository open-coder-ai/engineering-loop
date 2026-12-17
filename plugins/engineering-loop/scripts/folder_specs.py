"""Folder mode's specs store (FM-4d): a specs folder that is not a git repo is snapshotted where git commits.

The driver's specs writes (publish, stage, committed_text, committed_item, write_item) and the committed tests lock
ask git. In a specs folder recorded for folder mode that is a plain folder, the same names are answered from a snapshot
chain of the whole specs folder, kept in the loop's own home (outside the specs folder, as the driver's hash record is).
A specs folder that is a git repo, and every project in git mode, keeps the git path: specs_root() is None for them.

Best-effort, as folder mode is, and weaker than git in these ways: a snapshot holds the whole specs folder, not only the
named files; an edit made and undone between two snapshots is not seen; nothing is pushed; the store is files the
writer of the specs folder may be able to write too, so a rewritten store is found only against a head the person
kept; and no author is recorded.
"""
import contextlib
import functools
import hashlib
import json
import os

import folder_backend
import folder_lock
import loop_paths
import project_folder

STORE = "specs-store"


def specs_root(path):
    """Return the recorded specs folder that holds path when it is not a git repo, else None (git keeps its path)."""
    try:
        records = loop_paths.folder_records()
    except loop_paths.CannotCheck:
        return None
    real = os.path.realpath(os.path.expanduser(path))
    tops = sorted((os.path.realpath(one["specs"]) for one in records.values() if isinstance(one.get("specs"), str)),
                  key=len, reverse=True)
    top = next((one for one in tops if loop_paths.inside(real, one)), None)
    return top if top and loop_paths.production_root(top) is None else None


def store_of(root):
    """Return the folder that holds the snapshot chain of a specs folder (one per specs folder, shared by splits)."""
    name = hashlib.sha256(os.path.normcase(os.path.realpath(root)).encode("utf-8")).hexdigest()[:16]
    return os.path.join(loop_paths.home(), STORE, name)


@contextlib.contextmanager
def refusing():
    """Turn a snapshot-store refusal into the driver's own."""
    try:
        yield
    except (project_folder.Refused, folder_backend.Stop, OSError) as error:
        raise folder_lock.Refused(f"the specs store cannot be used: {getattr(error, 'strerror', None) or error}"
                                  ) from error


def newest(root):
    """Return (state, newest chain entry or None, its manifest {path: info}) for a specs folder's store."""
    state = store_of(root)
    if not os.path.exists(os.path.join(state, "log.jsonl")):
        return state, None, {}
    with refusing():
        entries = project_folder.entries_of(state)
        return (state, entries[-1][1], project_folder.files_of(state, entries[-1][1])) if entries else (state, None, {})


def digest(path):
    """Return the sha256 of a file's bytes, None when there is no such file."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise folder_lock.Refused(f"{path} cannot be read: {error.strerror or error}") from error


def differing(root, names):
    """Return the names (relative to the specs folder) whose bytes now differ from the newest snapshot's."""
    kept = newest(root)[2]
    return [name for name in names if digest(os.path.join(root, name)) != (
        kept.get(name.replace(os.sep, "/")) or {}).get("sha256")]


def under_root(ctx, path):
    """Return a path below ctx["specs"] named relative to the recorded specs folder (the store's names)."""
    below = os.path.join(os.path.realpath(ctx["specs"]), os.path.relpath(path, ctx["specs"]))
    return os.path.relpath(below, specs_root(ctx["specs"]))


def stage(repo, names, what):
    """Say whether the named files differ from the newest snapshot (git: the index against HEAD)."""
    return bool(differing(specs_root(repo), names))


def take(root, label):
    """Snapshot the specs folder under the store's chain lock, with the label a commit's subject would have."""
    state = store_of(root)
    with refusing(), project_folder.locked(state):
        project_folder.quietly(folder_backend.do_snapshot, state=state, root=root, label=label,
                               max_file_bytes=folder_backend.MAX_FILE_BYTES, max_entries=folder_backend.MAX_ENTRIES)


def publish(ctx, what, extra=()):
    """Snapshot the specs folder when a status file (or an extra) changed since the newest snapshot."""
    names = [under_root(ctx, path) for path in (ctx["status"], ctx["status_md"], *extra)]
    if stage(ctx["specs"], names, "the status files"):
        take(specs_root(ctx["specs"]), loop_paths.subject("status", what=what))


def kept_bytes(root, relative):
    """Return a file as the newest snapshot holds it, None when the snapshot lacks it."""
    state, entry, files = newest(root)
    info = files.get(relative.replace(os.sep, "/"))
    if entry is None or info is None:
        return None
    with refusing():
        return folder_backend.blob_bytes(state, relative, info, entry["n"])


def committed_text(ctx, spec, name):
    """Return a spec folder file as the newest snapshot holds it, or None (git: HEAD)."""
    kept = kept_bytes(specs_root(ctx["specs"]), under_root(ctx, os.path.join(spec, name)))
    return kept.decode("utf-8", "replace").strip() if kept is not None else None


def committed_item(ctx, name):
    """Return the item named in a spec folder's item.json as the newest snapshot holds it, or None."""
    text = committed_text(ctx, os.path.join(ctx["folder"], name), "item.json")
    try:
        data = json.loads(text) if text is not None else None
    except ValueError:
        return None
    return data.get("item") if isinstance(data, dict) else None


def write_item(ctx, status, feature):
    """Write the feature's item.json as project_step_clone.write_item does, and snapshot it where git commits it."""
    import project_run as run  # the driver's own readers; it imports this module first

    folder = run.spec_dir(ctx, feature)
    try:
        content = loop_paths.approved_content(os.path.join(folder, loop_paths.APPROVAL_FILE))
    except loop_paths.NotSet as error:
        raise folder_lock.Refused(str(error)) from error
    item = {"feature": feature, "base": status["branch"], "split_content": status["approval"],
            "feature_content": content}
    path = os.path.join(folder, loop_paths.ITEM)
    if run.read_json(path) != item:
        loop_paths.write_item(folder, item)
    if stage(ctx["specs"], [under_root(ctx, path)], "item.json"):
        take(specs_root(ctx["specs"]), loop_paths.subject("item", feature=feature))


def lock_bytes(folder, spec):
    """Return an item's tests lock as a plain specs folder holds it (as folder_lock.lock_bytes), else None."""
    if specs_root(folder) is None:
        return None
    return folder_lock.lock_bytes(os.path.join(folder, spec))


def form(call):
    """Decorate a driver specs write or read that asks git: in a plain specs folder the function of the same name here
    answers it. The first argument is the driver's context, or the specs folder itself."""
    @functools.wraps(call)
    def act(first, *args, **named):
        path = first["specs"] if isinstance(first, dict) else first
        if specs_root(path) is None:
            return call(first, *args, **named)
        return globals()[call.__name__](first, *args, **named)
    return act
