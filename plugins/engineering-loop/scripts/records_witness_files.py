"""The files of the records inside a project: whose they are, which are kept in the copy, and how one is read or
written."""
import contextlib
import os
import stat
import tempfile

import loop_paths
import records_looked
import records_place
from loop_paths_files import READ_FLAGS
from person_step_lock import waiting
from records_looked import fold
from records_witness_store import HINT, Store, Unvouched

TRUSTED = ("tests-lock.json", "approval.json", "status.json", "run-log.jsonl")  # what a step believes
PROGRAM = (*TRUSTED, "status.md", "item.json")
FIXED = (loop_paths.RESERVATION, loop_paths.CLAIM, loop_paths.LAYOUT)  # written once, by either path; never changed
WRITTEN = (".md", ".json", ".jsonl")  # what people and agents write there
RUN, LOG = ".run", "run-log.jsonl"
PASSING, LARGE = (".lock", ".tmp"), 1 << 20  # working files that are not kept: ends of names, and bytes
BINARY = os.O_BINARY if hasattr(os, "O_BINARY") else 0  # Windows: no line end is translated
DEEPEST = 3  # folders under the records folder where a step looks for features: project, split, feature
JUNCTIONS = hasattr(os.path, "isjunction")  # Windows' other kind of link, told apart since Python 3.12
BEHIND = ("{path} is a link, and the loop's notes are read only from the folder itself, so nothing was read or "
          "changed. A person puts the folder it leads to in its place, or takes the link away; what the loop keeps "
          "there is then put back by the next step")
UNLISTED = ("{path} can't be listed ({why}), so the loop's notes can't be told from what others wrote there. Nothing "
            "was changed. A person makes the folder readable, then runs the step again")
SECOND = ("{top} lies in a linked worktree; the loop's notes of this project are in {own}, for all its worktrees. "
          "Nothing was read. A person moves the folder in the worktree away, then runs the step again")
BARRED = "{path} is {what}, so the loop's notes are not written there; a person removes it, then runs the step again"


class Place:
    """A project's records folder and its copy."""

    def __init__(self, home, top, ident):
        self.top, self.ident, self.store = top, ident, Store(home, ident)

    def begun(self):
        """Say whether a copy was ever made: it is there, or the records name it."""
        return self.store.there() or os.path.lexists(os.path.join(self.top, ".git", HINT))

    def rel(self, path):
        """Return a path as the copy names it, however it was spelled."""
        path, real = os.path.abspath(path), os.path.realpath(path)
        if not (path + os.sep).startswith(self.top + os.sep):
            path = os.path.join(self.top, os.path.relpath(real, os.path.realpath(self.top)))
        return os.path.relpath(path, self.top).replace(os.sep, "/")

    def names(self, path):
        """Return every name the folder has for a step that was given this path: its readers build theirs on it."""
        path, rel = os.path.abspath(path), self.rel(path)
        short = path if rel == "." else path[:-len(rel) - 1] if path.replace(os.sep, "/").endswith("/" + rel) else ""
        return {name for name in (self.top, os.path.realpath(self.top), short) if name}


def folder_in(path):
    """Return the records folder a path names or lies in, or ''. Where the letter case of a name makes no difference,
    another spelling is the same folder."""
    while os.path.dirname(path) != path:
        above, name = os.path.split(path)
        plain = os.path.join(above, records_place.FOLDER)
        if name == records_place.FOLDER or name.casefold() == records_place.FOLDER and os.path.exists(plain) \
                and os.path.samefile(path, plain):
            return plain
        path = above
    return ""


def place_of(home, path):
    """Return the place a path of a project's own records folder belongs to, as the loop's home knows it, else None. A
    link to the folder leads to the same place; a folder of that name in a linked worktree is refused."""
    top = folder_in(os.path.abspath(path)) or folder_in(os.path.realpath(path))
    if not top:
        return None
    here = os.path.realpath(os.path.dirname(top))
    main = records_place.main_root(here)
    projects = loop_paths.read_links(home)["projects"]
    state, entry = records_place.standing(projects, main)
    entry = entry if state == records_place.MOVED else projects.get(main) or {}
    if not entry.get("id") or not records_place.own_place(entry.get("specs", ""), main):
        return None
    if here != main:
        if not os.path.lexists(top):
            return None
        raise Unvouched(SECOND.format(top=top, own=os.path.join(main, records_place.FOLDER)))
    return Place(home, top, entry["id"])


def moved(home, path):
    """Return the project a path of records belongs to when it lay elsewhere at the last step, else ''."""
    top = folder_in(os.path.abspath(path)) or folder_in(os.path.realpath(path))
    main = records_place.main_root(os.path.realpath(os.path.dirname(top))) if top else ""
    return main if main and records_place.standing(loop_paths.read_links(home)["projects"], main)[0] \
        == records_place.MOVED else ""


def kind(name):
    """Return 'program', 'fixed', 'written', 'working' (a run's `.run/`) or '' (not kept) for a path in the records. The
    letter case makes no difference: on some systems a step that opens the one name finds the other."""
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
    return [name for name in trusted(disk) if not fold(name).endswith(f"/{RUN}/{LOG}")
            or run_of(name) + "spec.md" in disk]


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


def unlisted(error):
    """Stop at a folder that can't be listed: what lies in it can't be told from what the loop left. One that went away
    in the meantime holds nothing."""
    if not isinstance(error, (FileNotFoundError, NotADirectoryError)):
        raise Unvouched(UNLISTED.format(path=error.filename, why=error.strerror)) from error


def elsewhere(top, inner, names):
    """Stop at a folder that is a link where a step looks for features and logs; deeper links are the person's own."""
    parts = [] if inner == "." else inner.casefold().split("/")
    for name in names if RUN not in parts else ():
        path = os.path.join(top, inner, name)
        if (len(parts) < DEEPEST or name.casefold() == RUN) and (
                os.path.islink(path) or JUNCTIONS and os.path.isjunction(path)):
            raise Unvouched(BEHIND.format(path=os.path.normpath(path)))


def on_disk(top):
    """Return {path in the records: contents, or None for what is no plain file} of every file that is kept, and note
    how each folder and each record only the program writes lay when it was read."""
    found, marks = {}, {}
    records_looked.STAMPS[top] = marks
    for folder, folders, files in os.walk(top, onerror=unlisted):
        inner = os.path.relpath(folder, top).replace(os.sep, "/")
        working = RUN in inner.casefold().split("/")
        if inner.casefold() == RUN or working and os.path.lexists(os.path.join(folder, ".git")):
            folders[:] = []  # checkouts: another repository's files
            continue
        elsewhere(top, inner, folders)
        folders[:] = [name for name in folders if name != ".git"]
        if not working:
            marks[folder] = records_looked.stamp(folder)
        for one in files:
            name, path = one if inner == "." else f"{inner}/{one}", os.path.join(folder, one)
            if (what := kind(name)) == "working":
                data = bytes_of(path, LARGE)
                found.update({} if data is None else {name: data})
            elif what:
                if what != "written":
                    marks[path] = records_looked.stamp(path)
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
