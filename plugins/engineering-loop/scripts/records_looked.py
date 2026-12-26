"""What the last look at a project's records found (records_witness), for the readers of a step: they judge the bytes
that were held against the loop's own copy, not what lies in the folder a moment later. Files nobody looked at are read
from the disk, as ever. This module knows no other one, so that every reader can use it."""
import io
import os
import unicodedata

FOUND = {}  # {a records folder, as a step names it: {path in it: contents} of what only the program writes}
STAMPS = {}  # {a records folder: {path: what os.stat said when it was looked at}, None when it did not lie still}
PROGRAM = ("tests-lock.json", "approval.json", "status.json", "run-log.jsonl", "status.md", "item.json")


def plain(name):
    """Return a name in the one form of its letters: a disk may list another form than git holds."""
    return name if name.isascii() else unicodedata.normalize("NFC", name)


def fold(name):
    """Return a name as a system reads it on which letter case makes no difference."""
    return plain(name).casefold()


def stamp(path):
    """Return what changes with every write to a file or a folder: the clock of a change is no program's to set (on
    Windows, the time of the last write stands for it). None when there is nothing."""
    try:
        seen = os.lstat(path)
    except OSError:
        return None
    return seen.st_ino, seen.st_mtime_ns, seen.st_ctime_ns, seen.st_size


def keep(folders, files):
    """Keep what a look found, under every name the records folder has for the step."""
    for folder in folders:
        FOUND[folder] = files


def found(path):
    """Return (whether a look answers for this path, its contents or None when it was not there)."""
    if fold(os.path.basename(path)) not in PROGRAM:
        return False, None
    path = os.path.abspath(path)
    for folder, files in FOUND.items():
        if path.startswith(folder + os.sep):
            name = path[len(folder) + 1:].replace(os.sep, "/")
            if name not in files and os.path.lexists(path):  # where the letter case of a name makes no difference
                name = next((one for one in files if fold(one) == fold(name)), name)
            return True, files.get(name)
    return False, None


def there(path):
    """Say whether a record is there, as os.path.exists does for one nobody looked at."""
    known, data = found(path)
    return data is not None if known else os.path.exists(path)


def raw(path):
    """Open a record to read its bytes; FileNotFoundError when it was not there."""
    known, data = found(path)
    if not known:
        return open(path, "rb")
    if data is None:
        raise FileNotFoundError(2, "No such file or directory", path)
    return io.BytesIO(data)


def text(path):
    """Open a record to read its UTF-8 text."""
    return io.TextIOWrapper(raw(path), encoding="utf-8")


def still(folder):
    """Say whether nothing in a records folder was written since the look: for what a reader takes from the disk."""
    marks = STAMPS.get(folder, {})
    return marks is not None and all(stamp(path) == mark for path, mark in marks.items())
