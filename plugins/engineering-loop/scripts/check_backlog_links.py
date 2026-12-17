"""Keep the by-path walk (no folder descriptors, as on Windows) from following a link put in a folder's place."""
import errno
import os
import stat

from check_backlog_text import shown
from loop_md import stop

WINDOWS = os.name == "nt"
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)  # 0 where an open cannot refuse a link (Windows)
LINK_TAGS = (0xA000000C, 0xA0000003)  # Windows reparse tags: a symbolic link and a junction


def is_link(info):
    """Say whether an lstat result is a symbolic link or a junction."""
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) in LINK_TAGS


def changed(path):
    """Stop (cannot check): the path is not what the listing showed."""
    stop(f"cannot check {shown(path)}: it changed while it was read")


def descended(parent, entry):
    """Return the descriptor of a folder opened inside the parent's, never through a link; stop if it was swapped."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        return os.open(entry.name, flags, dir_fd=parent)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT):
            changed(entry.path)
        stop(f"cannot check {shown(entry.path)}: {error.strerror}")


def real_folder(entry):
    """Return None after checking that the listed folder is still a folder and not a link (a walk by path)."""
    try:
        info = os.lstat(entry.path)
    except OSError:
        changed(entry.path)
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        changed(entry.path)


def under(path, root, dir_fd):
    """Stop when, with no folder descriptor, the file or a folder from it up to (not counting) root became a link.

    root is the folder the walk was asked to read, as the descriptor walk opens it: a root that is itself a link or a
    junction is the person's own choice, so only what the walk listed below it is checked."""
    if dir_fd is not None:
        return
    here = path
    try:
        while True:
            if is_link(os.lstat(here)):
                changed(path)
            above = os.path.dirname(here)
            if root is None or above == here or len(above) <= len(root):
                return
            here = above
    except OSError:
        changed(path)


def listed_size(entry, budget, stop_over, path):
    """Call stop_over(budget, path) when the listing's own size for a file passes what the walk may still hash, so a
    file that large is never opened (opening one can be slow where a scanner hooks the open); no size, no stop.

    On Windows the size is the file's own (lstat, which opens no data), not the folder listing's: the listing's size
    is the one its directory entry holds, which is not always the file's current one."""
    if entry is None or budget is None:
        return
    try:
        size = (os.lstat(path) if WINDOWS else entry.stat(follow_symlinks=False)).st_size
    except OSError:
        return
    if size > budget["left"]:
        stop_over(budget, path)


def open_refusal(path, error, shown):
    """Return the stop message for a file that could not be opened: Windows refuses to open a folder (permission
    denied), where elsewhere it opens and is found not to be a regular file."""
    if os.name == "nt" and os.path.isdir(path):
        return f"cannot check {shown(path)}: not a regular file"
    return f"cannot read {shown(path)}: {error.strerror}"
