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
PASSING, LARGE = (".lock", ".tmp"), 1 << 20  # working files that are not kept: ends of names, and bytes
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
    """Return 'program', 'fixed', 'written', 'working' (a run's `.run/`) or '' (not kept) for a path in the records."""
    parts = name.split("/")
    if RUN in parts[:-1]:
        if parts[-2:] == [RUN, LOG]:
            return "program"
        return "" if parts[0] == RUN or parts[-1].endswith(PASSING) else "working"
    if parts[-1] in PROGRAM:
        return "program"
    if parts[-1] in FIXED:
        return "fixed"
    return "written" if parts[-1].endswith(WRITTEN) or parts[-1] == loop_paths.IGNORE else ""


def run_of(name):
    """Return the feature folder, with its slash, of a path in a run's `.run/`."""
    parts = name.split("/")
    return "/".join([*parts[:parts.index(RUN)], ""])


def trusted(disk):
    """Return the records there that a step would believe."""
    return sorted(name for name in disk if name.split("/")[-1] in TRUSTED and kind(name) == "program")


def unknown(disk):
    """Return the records there that keep a first copy from being made: all that a step would believe, but the log of a
    small run, which has no spec and goes by the loop's home alone."""
    return [name for name in trusted(disk) if not name.endswith(f"/{RUN}/{LOG}") or run_of(name) + "spec.md" in disk]


def bytes_of(path, most=None):
    """Return a plain file's contents; None for a link or anything else that is no file of the loop's, and for one of
    more than `most` bytes."""
    try:
        seen = os.lstat(path)
        if not stat.S_ISREG(seen.st_mode) or most is not None and seen.st_size > most:
            return None
        with os.fdopen(waiting(os.open, path, READ_FLAGS | BINARY), "rb") as handle:
            return handle.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def on_disk(top):
    """Return {path in the records: contents, or None for what is no plain file} of every file that is kept."""
    found = {}
    for folder, folders, files in os.walk(top):
        inner = os.path.relpath(folder, top).replace(os.sep, "/")
        if inner == RUN or RUN in inner.split("/") and os.path.lexists(os.path.join(folder, ".git")):
            folders[:] = []  # checkouts: another repository's files
            continue
        folders[:] = [name for name in folders if name != ".git"]
        for one in files:
            name, path = one if inner == "." else f"{inner}/{one}", os.path.join(folder, one)
            if kind(name) == "working":
                data = bytes_of(path, LARGE)
                found.update({} if data is None else {name: data})
            elif kind(name):
                found[name] = bytes_of(path)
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
