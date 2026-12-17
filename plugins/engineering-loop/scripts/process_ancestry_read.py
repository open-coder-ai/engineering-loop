"""The reads of one process that need no walk: the Unreadable error and the Windows reads (a toolhelp snapshot of every
process, and one process's command line). process_ancestry.py walks the chain with them."""
import re


class Unreadable(Exception):
    """A process exists but its parent and name cannot be read."""


def windows_table():
    """Return {pid: (parent pid, exe name)} for every process, from a toolhelp snapshot; Unreadable when it fails."""
    try:
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                        ("exe", wintypes.WCHAR * 260)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        snapshot = kernel.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if snapshot in (None, 0, ctypes.c_void_p(-1).value):
            raise Unreadable("the process snapshot failed")
        table = {}
        try:
            entry = Entry()
            entry.size = ctypes.sizeof(Entry)
            more = kernel.Process32FirstW(ctypes.c_void_p(snapshot), ctypes.byref(entry))
            while more:
                table[entry.pid] = (entry.parent, entry.exe)
                more = kernel.Process32NextW(ctypes.c_void_p(snapshot), ctypes.byref(entry))
        finally:
            kernel.CloseHandle(ctypes.c_void_p(snapshot))
    except (OSError, AttributeError, TypeError, ValueError, ImportError) as error:
        raise Unreadable(f"the process snapshot could not be read: {error}") from error
    if not table:
        raise Unreadable("the process snapshot is empty")
    return table


def windows_created(pid):
    """Return when a process started (Windows, GetProcessTimes, 100 ns ticks), None when it cannot be opened."""
    try:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(ctypes.c_void_p(handle), *[ctypes.byref(each) for each in times]):
                return None
            return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    except (OSError, AttributeError, TypeError, ValueError, ImportError):
        return None


def real_parent(parent, child_created, parent_created):
    """Return the parent pid, or 0 when that pid now belongs to a process that started after the child: Windows
    reuses a pid at once and does not hand a dead parent's children to another process, so a pid that is now a
    younger process than the child is not its parent (the chain would loop through the child's own descendants)."""
    if child_created is not None and parent_created is not None and parent_created > child_created:
        return 0
    return parent


def windows_command_line(pid):
    """Return a process's command line (Windows, NtQueryInformationProcess, ProcessCommandLineInformation); Unreadable
    when it cannot be read: a runtime such as node.exe is no agent's name, its script is."""
    try:
        import ctypes
        kernel, ntdll = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            raise Unreadable(f"process {pid} cannot be opened to read its command line")
        try:
            size = ctypes.c_ulong(0)
            ntdll.NtQueryInformationProcess(ctypes.c_void_p(handle), 60, None, 0, ctypes.byref(size))  # sizes it
            buffer = ctypes.create_string_buffer(max(size.value, 16))
            status = ntdll.NtQueryInformationProcess(ctypes.c_void_p(handle), 60, buffer, len(buffer),
                                                     ctypes.byref(size))
            if status != 0:
                raise Unreadable(f"process {pid}'s command line was refused (status {status & 0xFFFFFFFF:#x})")
            length = int.from_bytes(buffer.raw[:2], "little")  # a UNICODE_STRING: Length, MaximumLength, Buffer
            pointer = int.from_bytes(buffer.raw[ctypes.sizeof(ctypes.c_void_p):2 * ctypes.sizeof(ctypes.c_void_p)],
                                     "little")
            return ctypes.wstring_at(pointer, length // 2) if pointer else ""
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    except (OSError, AttributeError, TypeError, ValueError, ImportError) as error:
        raise Unreadable(f"process {pid}'s command line could not be read: {error}") from error


def command_words(line):
    """Return the words of a Windows command line: a quoted part is one word."""
    return [quoted or plain for quoted, plain in re.findall(r'"([^"]*)"|(\S+)', line)]
