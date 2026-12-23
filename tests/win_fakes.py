"""A stand-in for the Windows file calls, built on POSIX paths, so loop_paths_win's checks run where there is no Windows.

A symlink stands for a reparse point (a symlink or a junction); `aliases` makes a path report another final path, as a
short 8.3 name does; `moved` makes every folder report a path it is not at, as a folder renamed under a handle does."""
import os
import stat
import sys

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_paths_win as win  # noqa: E402


class Handle:
    """What CreateFileW returns: the path it opened, whether that was a link itself, and a descriptor for the rest."""

    def __init__(self, path, link, fd):
        self.path, self.link, self.fd = path, link, fd


class FakeKernel:
    """The Kernel's calls on POSIX paths."""

    sep = "/"

    def __init__(self):
        self.aliases, self.moved, self.opened, self.closed, self.removed = {}, set(), [], [], []

    @staticmethod
    def extend(path):
        """Return the path as written (there is no extended-length form here)."""
        return os.path.abspath(path)

    def create(self, path, access, share, disposition, flags):
        """Open or create path; a symlink is opened as itself."""
        self.opened.append((path, access, share, disposition, flags))
        if disposition == win.CREATE_NEW:
            return Handle(path, False, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        if not flags & win.OPEN_REPARSE_POINT:
            raise AssertionError("a path was opened in a way that follows a link")
        if os.path.islink(path):
            os.lstat(path)
            return Handle(path, True, None)
        return Handle(path, False, os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)))

    def info(self, handle):
        """Return (attributes, type): a link has the reparse bit, a folder the folder bit, a pipe is not a disk file."""
        if handle.link:
            return win.FILE_ATTRIBUTE_REPARSE_POINT | (win.FILE_ATTRIBUTE_DIRECTORY if os.path.isdir(handle.path) else 0), 1
        mode = os.fstat(handle.fd).st_mode
        return (win.FILE_ATTRIBUTE_DIRECTORY if stat.S_ISDIR(mode) else 0), (1 if stat.S_ISREG(mode) or stat.S_ISDIR(mode)
                                                                              else 3)

    def final_path(self, handle):
        """Return where the handle is: the real place of its folder, then the name (or its alias)."""
        path = os.path.join(os.path.realpath(os.path.dirname(handle.path)), os.path.basename(handle.path))
        if handle.path in self.moved:
            return path + ".moved"
        return self.aliases.get(path, path)

    def attributes(self, path):
        """Return the attributes of the path itself."""
        info = os.lstat(path)
        return (win.FILE_ATTRIBUTE_REPARSE_POINT if stat.S_ISLNK(info.st_mode) else 0) | (
            win.FILE_ATTRIBUTE_DIRECTORY if stat.S_ISDIR(info.st_mode) else 0)

    def remove(self, handle, attributes):
        """Remove the file the handle holds (the real call clears the read-only bit on the handle, then deletes)."""
        self.removed.append(handle.path)
        os.remove(handle.path)

    def close(self, handle):
        """Close a handle."""
        self.closed.append(handle.path)
        if handle.fd is not None:
            os.close(handle.fd)

    def to_fd(self, handle, flags):
        """Hand the descriptor over."""
        return handle.fd
