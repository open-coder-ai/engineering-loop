"""The Windows calls the held-folder code needs (kernel32 through ctypes), by name, so a test can replace them."""
import errno
import os

FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT = 0x10, 0x400
FILE_TYPE_DISK = 1
GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
SHARE_READ, SHARE_WRITE, SHARE_DELETE = 1, 2, 4
CREATE_NEW, OPEN_EXISTING = 1, 3
BACKUP_SEMANTICS, OPEN_REPARSE_POINT = 0x02000000, 0x00200000
READONLY_NORMAL, READONLY = 0x80, 0x01
DELETE, WRITE_ATTRIBUTES = 0x00010000, 0x100
BASIC_INFO, DISPOSITION_INFO = 0, 4  # FILE_INFO_BY_HANDLE_CLASS values


def extended(path):
    """Return an absolute path in the extended-length form (`\\\\?\\C:\\...`), which has no 260-character limit and
    which Windows takes as written (no `..`, no forward slash). A path already in the extended or the device form
    (`\\\\.\\C:\\...`) is the one Windows takes as written, so it is returned as it is."""
    if path.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def alive_windows(pid):
    """Say whether a Windows process is still running. No handle means gone only for error 87 (no such process):
    another user's or an administrator's process refuses one (5) and is there. One that has exited can still be opened
    while anything holds a handle to it (its parent's Popen, say), so its exit code must be STILL_ACTIVE (259) too."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() != 87
    try:
        code = wintypes.DWORD()
        return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
    finally:
        kernel.CloseHandle(handle)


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
