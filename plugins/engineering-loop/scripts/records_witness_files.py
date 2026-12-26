"""The files of the records inside a project: whose they are, which are kept in the copy, and how one is read or
written."""
import contextlib
import os
import stat
import tempfile

import loop_paths
import records_place
from loop_paths_files import READ_FLAGS
from person_step_lock import waiting
from records_witness_store import Store, Unvouched

TRUSTED = ("tests-lock.json", "approval.json", "status.json", "run-log.jsonl")  # what a step believes
PROGRAM = (*TRUSTED, "status.md", "item.json")
FIXED = (loop_paths.RESERVATION, loop_paths.CLAIM, loop_paths.LAYOUT)  # written once, by either path; never changed
WRITTEN = (".md", ".json", ".jsonl")  # what people and agents write there
RUN, LOG = ".run", "run-log.jsonl"
BINARY = os.O_BINARY if hasattr(os, "O_BINARY") else 0  # Windows: no line end is translated
BARRED = "{path} is {what}, so the loop's notes are not written there; a person removes it, then runs the step again"


class Place:
    """A project's records folder and its copy."""

    def __init__(self, home, top, ident):
        self.top, self.ident, self.store = top, ident, Store(home, ident)

    def rel(self, path):
        """Return a path as the copy names it."""
        return os.path.relpath(os.path.abspath(path), self.top).replace(os.sep, "/")


def place_of(home, path):
    """Return the place a path of a project's own records folder belongs to, as the loop's home knows it, else None."""
    top = os.path.abspath(path)
    while os.path.basename(top) != records_place.FOLDER:
        if os.path.dirname(top) == top:
            return None
        top = os.path.dirname(top)
    main = os.path.realpath(os.path.dirname(top))
    projects = loop_paths.read_links(home)["projects"]
    state, entry = records_place.standing(projects, main)
    entry = entry if state == records_place.MOVED else projects.get(main) or {}
    if not entry.get("id") or not records_place.own_place(entry.get("specs", ""), main):
        return None
    return Place(home, top, entry["id"])


def kind(name):
    """Return 'program', 'fixed', 'written' or '' (not kept) for a path in the records."""
    parts = name.split("/")
    if RUN in parts[:-1]:
        return "program" if parts[-2:] == [RUN, LOG] else ""
    if parts[-1] in PROGRAM:
        return "program"
    if parts[-1] in FIXED:
        return "fixed"
    return "written" if parts[-1].endswith(WRITTEN) or parts[-1] == loop_paths.IGNORE else ""


def bytes_of(path):
    """Return a plain file's contents; None for a link or anything else that is no file of the loop's."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with os.fdopen(waiting(os.open, path, READ_FLAGS | BINARY), "rb") as handle:
            return handle.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def on_disk(top):
    """Return {path in the records: contents, or None for what is no plain file} of every file that is kept."""
    found = {}
    for folder, folders, files in os.walk(top):
        if os.path.basename(folder) == RUN:
            folders[:], files = [], [name for name in files if name == LOG]
        folders[:] = [name for name in folders if name != ".git"]
        inner = os.path.relpath(folder, top).replace(os.sep, "/")
        for one in files:
            name = one if inner == "." else f"{inner}/{one}"
            if kind(name):
                found[name] = bytes_of(os.path.join(folder, one))
    return found


def put_file(top, name, data):
    """Write (or, with None, take away) one record; never through a link, and whole or not at all."""
    parts, folder = name.split("/"), top
    for part in ("", *parts[:-1]):
        folder = os.path.join(folder, part) if part else folder
        if data is not None:
            with contextlib.suppress(FileExistsError):
                os.mkdir(folder)
        if os.path.lexists(folder) and (os.path.islink(folder) or not os.path.isdir(folder)):
            raise Unvouched(BARRED.format(path=folder, what="a link" if os.path.islink(folder) else "no folder"))
    path = os.path.join(folder, parts[-1])
    if os.path.isdir(path) and not os.path.islink(path):
        raise Unvouched(BARRED.format(path=path, what="a folder"))
    if data is None:
        with contextlib.suppress(FileNotFoundError):
            waiting(os.remove, path)
        return
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.chmod(temporary, 0o644)
        waiting(os.replace, temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise
