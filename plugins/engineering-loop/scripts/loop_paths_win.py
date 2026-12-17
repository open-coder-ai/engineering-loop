"""Open, list, make and remove names below an open folder on Windows, where Python has no dir_fd.

A folder is held open by a handle that denies delete and rename (no FILE_SHARE_DELETE), so while the loop holds it
the folder and every folder above it keep their place. A name below it is opened by the folder's final path plus the
name, as the reparse point itself (FILE_FLAG_OPEN_REPARSE_POINT: a symlink or a junction is never followed), and the
open handle is then checked, not the path: it is no reparse point, it is a disk file or a folder, and its final path
(GetFinalPathNameByHandleW) is the folder's final path plus the very name asked for. A name that reaches another file
(a short 8.3 name, a trailing dot or space, an alternate data stream, a device name) is refused: a name with a stream,
a device name or a trailing dot or space by `plain_name` before the open, and any name that reaches another place,
a short 8.3 name among them, by the final-path comparison after it. `plain_name` alone does not refuse a short name;
`lstat`, `mkdir`, `rmdir`, `rename` and the unlink of a reparse point act on the path with no after-check, so a caller
gives them names that its own grammar has already kept free of `~`."""
import errno
import os
import re
import stat

from loop_paths_wincalls import (BACKUP_SEMANTICS, BASIC_INFO, CREATE_NEW, DELETE, DISPOSITION_INFO,  # noqa: F401
                                 FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT, FILE_TYPE_DISK, GENERIC_READ,
                                 GENERIC_WRITE, OPEN_EXISTING, OPEN_REPARSE_POINT, READONLY, READONLY_NORMAL,
                                 SHARE_DELETE, SHARE_READ, SHARE_WRITE, WRITE_ATTRIBUTES, Kernel, extended)

DEVICE_NAME = re.compile(r"^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3])(?:\..*)?$",
                         re.IGNORECASE)
FORBIDDEN_CHARS = re.compile(r'[\x00-\x1f\\/:*?"<>|]')


def plain_name(name):
    """Return whether a name below a folder is one Windows opens as itself: no separator, no stream (a colon), no
    device name, no trailing dot or space (Windows drops both), not `.` or `..`, no wildcard. A short 8.3 name (a
    `~` and a digit) passes here and is refused by the final-path check after the open."""
    return bool(name) and name not in (".", "..") and not FORBIDDEN_CHARS.search(name) \
        and not name.endswith((".", " ")) and not DEVICE_NAME.match(name)


class Folder:
    """A folder held open: its final path is what every name below it is checked against."""

    def __init__(self, kernel, handle, path):
        self.kernel, self.handle, self.path = kernel, handle, path

    def still_here(self):
        """Raise OSError when the held folder is no longer at the path it was opened at."""
        if not same_path(self.kernel.final_path(self.handle), self.path):
            raise OSError(errno.EACCES, "the folder moved while it was held", self.path)

    def where(self, name):
        """Return the full path of a name below the folder, after checking the folder is still where it was."""
        if not plain_name(name):
            raise OSError(errno.EINVAL, "a name Windows would not open as itself", name)
        self.still_here()
        return self.path + self.kernel.sep + name


def same_path(left, right):
    """Return whether two final paths name one place (Windows ignores case; `\\\\?\\` is no part of the place)."""
    return left.casefold() == right.casefold()


class Windows:
    """The below-a-folder calls on Windows handles; the same names and results as the descriptor calls."""

    def __init__(self, kernel):
        self.kernel = kernel

    def checked(self, handle, path, folder, made=False):
        """Check an open handle is the thing asked for (not a link, the right kind, at the right path) or close it; a
        file this very call made (`made`) is removed through the handle too, so a refused name leaves nothing behind."""
        kernel = self.kernel
        try:
            attributes, kind = kernel.info(handle)
            if attributes & FILE_ATTRIBUTE_REPARSE_POINT:
                raise OSError(errno.ELOOP, "a link (a symlink or a junction)", path)
            if bool(attributes & FILE_ATTRIBUTE_DIRECTORY) != folder:
                raise OSError(errno.ENOTDIR if folder else errno.EISDIR, "not the kind of file expected", path)
            if not folder and kind != FILE_TYPE_DISK:
                raise OSError(errno.EINVAL, "not a disk file", path)
            if not same_path(kernel.final_path(handle), path):
                raise OSError(errno.EACCES, "the name reaches another place", path)
        except BaseException:
            if made:
                try:
                    kernel.remove(handle, kernel.info(handle)[0])
                except OSError:
                    pass
            kernel.close(handle)
            raise

    def open_dir(self, path):
        """Open a folder by its path (a link as the last name is refused) and hold it."""
        asked = self.kernel.extend(path)
        handle = self.kernel.create(asked, GENERIC_READ, SHARE_READ | SHARE_WRITE, OPEN_EXISTING,
                                    BACKUP_SEMANTICS | OPEN_REPARSE_POINT)
        try:
            attributes, _ = self.kernel.info(handle)
            if attributes & FILE_ATTRIBUTE_REPARSE_POINT or not attributes & FILE_ATTRIBUTE_DIRECTORY:
                raise OSError(errno.ELOOP if attributes & FILE_ATTRIBUTE_REPARSE_POINT else errno.ENOTDIR,
                              "a link or not a folder", path)
            return Folder(self.kernel, handle, self.kernel.final_path(handle))
        except BaseException:
            self.kernel.close(handle)
            raise

    def open_child_dir(self, parent, name):
        """Open a folder by name below a held folder, never through a link."""
        full = parent.where(name)
        handle = self.kernel.create(full, GENERIC_READ, SHARE_READ | SHARE_WRITE, OPEN_EXISTING,
                                    BACKUP_SEMANTICS | OPEN_REPARSE_POINT)
        self.checked(handle, full, True)
        return Folder(self.kernel, handle, full)

    def open_file(self, parent, name, flags, mode=0o600):
        """Open a regular file below a held folder for reading, or create it (never over one) for writing."""
        full = parent.where(name)
        create = bool(flags & os.O_CREAT)
        handle = self.kernel.create(
            full, GENERIC_WRITE | DELETE if create else GENERIC_READ,
            SHARE_READ | SHARE_WRITE | (0 if create else SHARE_DELETE), CREATE_NEW if create else OPEN_EXISTING,
            OPEN_REPARSE_POINT | (READONLY if create and not mode & 0o222 else READONLY_NORMAL))
        self.checked(handle, full, False, made=create)
        return self.kernel.to_fd(handle, os.O_WRONLY if create else os.O_RDONLY)

    def listdir(self, parent):
        """List a held folder's names."""
        parent.still_here()
        return os.listdir(parent.path)

    def lstat(self, parent, name):
        """Return the stat of a name itself; a symlink or a junction reads as a link (never as what it points at)."""
        full = parent.where(name)
        attributes = self.kernel.attributes(full)
        if attributes & FILE_ATTRIBUTE_REPARSE_POINT:
            return os.stat_result((stat.S_IFLNK | 0o777, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        return os.lstat(full)

    def mkdir(self, parent, name, mode=0o600):
        """Make a folder below a held folder."""
        os.mkdir(parent.where(name))

    def unlink(self, parent, name):
        """Remove a file (or a link itself) below a held folder."""
        full, kernel = parent.where(name), self.kernel
        handle = kernel.create(full, DELETE | WRITE_ATTRIBUTES, SHARE_READ | SHARE_WRITE | SHARE_DELETE, OPEN_EXISTING,
                               BACKUP_SEMANTICS | OPEN_REPARSE_POINT)
        try:
            attributes, _ = kernel.info(handle)
            link = attributes & FILE_ATTRIBUTE_REPARSE_POINT
            if attributes & FILE_ATTRIBUTE_DIRECTORY and not link:
                raise IsADirectoryError(errno.EISDIR, "a folder, not a file", full)
            if not link and not same_path(kernel.final_path(handle), full):
                raise OSError(errno.EACCES, "the name reaches another place", full)
            if not (link and attributes & FILE_ATTRIBUTE_DIRECTORY):
                kernel.remove(handle, attributes)  # the file this handle holds, its read-only bit cleared on the handle
                return
        finally:
            kernel.close(handle)
        os.rmdir(full)  # a junction goes by rmdir; its target is untouched

    def rmdir(self, parent, name):
        """Remove an empty folder below a held folder."""
        os.rmdir(parent.where(name))

    def rename(self, parent, old, new):
        """Rename a name to another in one held folder, replacing a file there."""
        os.replace(parent.where(old), parent.where(new))

    def close(self, handle):
        """Close a folder handle or a file descriptor."""
        if isinstance(handle, Folder):
            self.kernel.close(handle.handle)
        else:
            os.close(handle)

