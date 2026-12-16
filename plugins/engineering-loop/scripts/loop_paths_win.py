"""Open, list, make and remove names below an open folder on Windows, where Python has no dir_fd.

A folder is held open by a handle that denies delete and rename (no FILE_SHARE_DELETE), so while the loop holds it
the folder and every folder above it keep their place. A name below it is opened by the folder's final path plus the
name, as the reparse point itself (FILE_FLAG_OPEN_REPARSE_POINT: a symlink or a junction is never followed), and the
open handle is then checked, not the path: it is no reparse point, it is a disk file or a folder, and its final path
(GetFinalPathNameByHandleW) is the folder's final path plus the very name asked for. A name that reaches another file
(a short 8.3 name, a trailing dot or space, an alternate data stream, a device name) is refused before and after."""
import errno
import os
import re
import stat

FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT = 0x10, 0x400
FILE_TYPE_DISK = 1
GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
SHARE_READ, SHARE_WRITE, SHARE_DELETE = 1, 2, 4
CREATE_NEW, OPEN_EXISTING = 1, 3
BACKUP_SEMANTICS, OPEN_REPARSE_POINT = 0x02000000, 0x00200000
READONLY_NORMAL, READONLY = 0x80, 0x01
DELETE, WRITE_ATTRIBUTES = 0x00010000, 0x100
BASIC_INFO, DISPOSITION_INFO = 0, 4  # FILE_INFO_BY_HANDLE_CLASS values
DEVICE_NAME = re.compile(r"^(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3])(?:\..*)?$",
                         re.IGNORECASE)
FORBIDDEN_CHARS = re.compile(r'[\x00-\x1f\\/:*?"<>|]')


def plain_name(name):
    """Return whether a name below a folder is one Windows opens as itself: no separator, no stream (a colon), no
    device name, no trailing dot or space (Windows drops both), not `.` or `..`, no wildcard."""
    return bool(name) and name not in (".", "..") and not FORBIDDEN_CHARS.search(name) \
        and not name.endswith((".", " ")) and not DEVICE_NAME.match(name)


def extended(path):
    """Return an absolute path in the extended-length form (`\\\\?\\C:\\...`), which has no 260-character limit and
    which Windows takes as written (no `..`, no forward slash)."""
    if path.startswith("\\\\?\\"):
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


class Kernel:
    """The few Windows calls the loop needs, by name, so a test can replace them where there is no Windows."""

    sep = "\\"
    extend = staticmethod(extended)

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        lib = ctypes.WinDLL("kernel32", use_last_error=True)
        lib.CreateFileW.restype = ctypes.c_void_p
        lib.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                    wintypes.DWORD, ctypes.c_void_p]
        lib.GetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.GetFileType.argtypes = [ctypes.c_void_p]
        lib.GetFileType.restype = wintypes.DWORD
        lib.GetFinalPathNameByHandleW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        lib.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
        lib.GetFileAttributesW.restype = wintypes.DWORD  # not the default int: an error is 0xFFFFFFFF, not -1
        lib.CloseHandle.argtypes = [ctypes.c_void_p]
        lib.GetFinalPathNameByHandleW.restype = wintypes.DWORD
        self.lib = lib

    def fail(self, path):
        """Raise the OSError the last Windows error stands for."""
        code = self.ctypes.get_last_error()
        number = errno.ENOENT if code in (2, 3) else errno.EEXIST if code in (80, 183) else errno.EACCES
        raise OSError(number, os.strerror(number), path)

    def create(self, path, access, share, disposition, flags):
        """Open or create a path as written; return the handle."""
        found = self.lib.CreateFileW(path, access, share, None, disposition, flags, None)
        if found is None or found == self.ctypes.c_void_p(-1).value:
            self.fail(path)
        return found

    def info(self, handle):
        """Return (attributes, file type) of an open handle."""
        class Info(self.ctypes.Structure):
            _fields_ = [("attributes", self.wintypes.DWORD), ("times", self.wintypes.DWORD * 6),
                        ("volume", self.wintypes.DWORD), ("high", self.wintypes.DWORD), ("low", self.wintypes.DWORD),
                        ("links", self.wintypes.DWORD), ("index", self.wintypes.DWORD * 2)]
        data = Info()
        if not self.lib.GetFileInformationByHandle(handle, self.ctypes.byref(data)):
            self.fail("handle")
        return data.attributes, self.lib.GetFileType(handle)

    def final_path(self, handle):
        """Return the final path (extended-length form) the handle is at."""
        size = self.lib.GetFinalPathNameByHandleW(handle, None, 0, 0)
        if not size:
            self.fail("handle")
        buffer = self.ctypes.create_unicode_buffer(size + 1)
        if not self.lib.GetFinalPathNameByHandleW(handle, buffer, size + 1, 0):
            self.fail("handle")
        return buffer.value

    def attributes(self, path):
        """Return the attributes of a path itself (a link is not followed), or raise FileNotFoundError."""
        found = self.lib.GetFileAttributesW(path)
        if found == 0xFFFFFFFF:
            raise FileNotFoundError(errno.ENOENT, "not found", path)
        return found

    def remove(self, handle, attributes):
        """Remove the file an open handle holds (opened with DELETE and WRITE_ATTRIBUTES): clear its read-only bit on
        the handle, then mark it for deletion, which happens when the handle is closed."""
        ctypes, wintypes = self.ctypes, self.wintypes
        lib = self.lib
        lib.SetFileInformationByHandle.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

        class Basic(ctypes.Structure):  # FILE_BASIC_INFO: a time of 0 leaves that time as it is
            _fields_ = [("times", ctypes.c_longlong * 4), ("attributes", wintypes.DWORD)]
        if attributes & READONLY:
            basic = Basic()
            basic.attributes = (attributes & ~READONLY) or READONLY_NORMAL
            if not lib.SetFileInformationByHandle(handle, BASIC_INFO, ctypes.byref(basic), ctypes.sizeof(basic)):
                self.fail("handle")
        mark = ctypes.c_ubyte(1)  # FILE_DISPOSITION_INFO.DeleteFile
        if not lib.SetFileInformationByHandle(handle, DISPOSITION_INFO, ctypes.byref(mark), ctypes.sizeof(mark)):
            self.fail("handle")

    def close(self, handle):
        """Close a handle."""
        self.lib.CloseHandle(handle)

    def to_fd(self, handle, flags):
        """Return a binary descriptor for a file handle (it owns the handle from here; a text-mode one would turn CRLF
        into LF and stop at a Ctrl-Z, and a git index holds both)."""
        import msvcrt
        return msvcrt.open_osfhandle(handle, flags | os.O_BINARY)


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

