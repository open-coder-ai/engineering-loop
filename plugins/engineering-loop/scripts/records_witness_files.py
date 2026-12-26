"""The files of the records inside a project: whose they are, which are kept in the copy, and how one is read or
written."""
import contextlib
import os
import stat
import tempfile
import unicodedata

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
LINK = ("{path} is a link, and the loop's notes are never read through one. Nothing was changed. A person removes it; "
        "what the loop keeps in its place is then put back by the next step")
UNLISTED = ("{path} can't be listed ({why}), so the loop can't tell what lies there. Nothing was changed. A person "
            "makes it readable, then runs the step again")
STRAY = ("{path} lies in a linked worktree, and the loop keeps this project's notes in {top}. Nothing was changed. Run "
         "the step with the folder there")


class Place:
    """A project's records folder and its copy."""

    def __init__(self, home, top, ident):
        self.top, self.ident, self.store = top, ident, Store(home, ident)

    def rel(self, path):
        """Return a path as the copy names it."""
        path = os.path.abspath(path)
        if path != self.top and not path.startswith(self.top + os.sep):  # it came through a link
            path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        return os.path.relpath(path, self.top).replace(os.sep, "/")


def place_of(home, path):
    """Return the place a path of a project's own records folder belongs to, as the loop's home knows it, else None; a
    path through a link belongs where it leads."""
    return place_at(home, os.path.abspath(path)) or place_at(home, os.path.realpath(path))


def stray(home, path):
    """Refuse the records folder a linked worktree holds, where the project's own lies in its main checkout."""
    top = os.path.realpath(path)
    while os.path.basename(top) != records_place.FOLDER and os.path.dirname(top) != top:
        top = os.path.dirname(top)
    tree = os.path.dirname(top)
    main = records_place.main_root(tree)
    own = os.path.join(main, records_place.FOLDER)
    if not records_place.same(main, tree) and place_at(home, own):
        raise Unvouched(STRAY.format(path=top, top=own))


def place_at(home, top):
    """Return the place of a path that is spelled with the folder's name, else None."""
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


def plain(name):
    """Return a name in the one form of its letters: a disk may list another form than git holds."""
    return name if name.isascii() else unicodedata.normalize("NFC", name)


def fold(name):
    """Return a name as a disk reads it for which letter case does not count."""
    return plain(name).casefold()


def one_place(top, name, other):
    """Say whether two paths in the records are one file on this disk."""
    try:
        return os.path.samefile(os.path.join(top, name), os.path.join(top, other))
    except OSError:
        return False


def respelled(top, disk, held):
    """Return {the name the copy holds: the one the disk lists} of the files that were only given other letters."""
    gone = {fold(name): name for name in held if name not in disk}
    new = {gone[fold(name)]: name for name in disk if name not in held and fold(name) in gone} if gone else {}
    return {name: other for name, other in new.items() if one_place(top, name, other)}


def kind(name):
    """Return 'program', 'fixed', 'written', 'working' (a run's `.run/`) or '' (not kept) for a path in the records. In
    other letters it is the same: a disk may open it under the loop's own name."""
    parts = fold(name).split("/")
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
    return "/".join([*parts[:fold(name).split("/").index(RUN)], ""])


def run_there(top, name):
    """Say whether the `.run/` a working file belongs to is there: then a file that is not was moved or deleted by the
    run itself."""
    return os.path.isdir(os.path.join(top, *run_of(name).split("/")[:-1], RUN))


def trusted(disk):
    """Return the records there that a step would believe."""
    return sorted(name for name in disk if fold(name).split("/")[-1] in TRUSTED and kind(name) == "program")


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


def linked(path):
    """Say whether a folder is a link, or a junction of Windows."""
    return os.path.islink(path) or getattr(os.path, "isjunction", os.path.islink)(path)


def on_disk(top):
    """Return {path in the records: contents, or None for what is no plain file} of every file that is kept. A folder
    that can't be seen into is refused, but for one in a run's own working folder."""
    found = {}

    def unlisted(error):
        """Refuse a folder that is there and can't be listed."""
        inside = fold(os.path.relpath(error.filename, top).replace(os.sep, "/")).split("/")
        if not isinstance(error, FileNotFoundError) and RUN not in inside[:-1]:
            raise Unvouched(UNLISTED.format(path=error.filename, why=error.strerror)) from error
    for folder, folders, files in os.walk(top, onerror=unlisted):
        inner = os.path.relpath(folder, top).replace(os.sep, "/")
        within = RUN in fold(inner).split("/")
        if fold(inner) == RUN or within and os.path.lexists(os.path.join(folder, ".git")):
            folders[:] = []  # checkouts: another repository's files
            continue
        folders[:] = [name for name in folders if name != ".git"]
        if link := next((path for name in ([] if within else folders) if linked(path := os.path.join(folder, name))),
                        None):
            raise Unvouched(LINK.format(path=link))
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
