"""What a glob word names on disk, listed within a count, a time and the hook's clock."""
import glob
import os
import re
import time

from gate_base_clock import check_clock

MAGIC = re.compile(r"[*?[]")  # what glob itself reads as a pattern
SECONDS = 5  # the most one glob word may take to list


def folder_before(text, separators=(os.sep, os.altsep)):
    """Return the folder a glob's literal text starts in: what lies before its last separator (os.sep or, where a path
    may spell it so, os.altsep: on Windows `C:\\work\\mine/big/d0` is `C:\\work\\mine/big`), or the root."""
    cut = max(text.rfind(separator) for separator in separators if separator)
    if re.fullmatch(r"[A-Za-z]:", text[:cut]):
        return text[:cut + 1]  # `C:\*` starts at the drive's root; `C:` alone is that drive's current folder
    return text[:cut] if cut > 0 else os.sep


def listed(pattern, limit):
    """Return what glob.glob(pattern) names, or None past `limit` names at any level or past SECONDS: the word is then
    unread, never one that names nothing. The hook's own clock raises OutOfTime on the way."""
    return walked(pattern, limit, time.monotonic() + SECONDS)


def walked(pattern, limit, until):
    """Return listed's names, one level of the pattern at a time, so that no level is walked without a bound."""
    folder, name = os.path.split(pattern)
    folders = [folder]
    if folder != pattern and MAGIC.search(folder):
        folders = walked(folder, limit, until)
        if folders is None:
            return None
    found = []
    for place in folders:
        check_clock()
        if MAGIC.search(name):
            for match in glob.iglob(os.path.join(glob.escape(place), name)):
                found.append(os.path.join(place, os.path.basename(match)))
                if len(found) > limit:
                    break
        elif os.path.lexists(os.path.join(place, name)) if name else os.path.isdir(place):
            found.append(os.path.join(place, name))
        if len(found) > limit or time.monotonic() > until:
            return None
    return found
