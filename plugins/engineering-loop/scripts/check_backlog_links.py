"""Keep the by-path walk (no folder descriptors, as on Windows) from following a link put in a folder's place."""
import errno
import os
import stat

from check_backlog_text import shown
from loop_md import stop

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
    """Stop when, with no folder descriptor, the file is a link or a folder from it up to root became one."""
    if dir_fd is not None:
        return
    here = path
    try:
        while True:
            if is_link(os.lstat(here)):
                changed(path)
            above = os.path.dirname(here)
            if root is None or above == here or len(above) < len(root):
                return
            here = above
    except OSError:
        changed(path)
