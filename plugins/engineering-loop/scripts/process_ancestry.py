"""Whether an agent's process is among this process's ancestors: the check a cleared environment cannot get round.

A person's step (person_step.STEPS) tells an agent's shell from a person's own terminal by the markers CLAUDECODE,
AI_AGENT and CHOCK_AGENT_COMMIT. Inline code can clear them without naming them (a name built from parts, or
os.execve with a fresh environment), so the step also reads its parent chain: a `claude` process, or another listed
agent, among its ancestors makes it an agent's shell whatever the environment says. A person's own terminal has no
agent ancestor and is untouched.

Fail safe: a process that exists but cannot be read (no /proc entry readable, no `ps`, no Windows snapshot, a chain
longer than MAX_HOPS or one that loops) is never a pass; it counts as an agent's. A process that is gone (a parent
that exited, which the system gave to its reaper, or which Windows leaves a dangling number for) ends the chain: that
is how a daemonised process leaves its parents, and it is a limit of this check (SECURITY.md, the cooperating agent).
"""
import errno
import os
import re
import subprocess

# the agents' own programs, as gate_agents.AGENTS names them; Cursor's editor is not one (its terminal is a person's):
# its agent is cursor-agent
AGENT_PROGRAMS = ("claude", "codex", "copilot", "cursor-agent", "droid", "gemini", "kimi", "opencode")
RUNTIMES = ("node", "nodejs", "bun", "deno", "python", "python3", "py", "pythonw")  # run an agent's script
SUFFIXES = (".exe", ".js", ".mjs", ".cjs", ".py")
MAX_HOPS = 64


class Unreadable(Exception):
    """A process exists but its parent and name cannot be read."""


def program(word):
    """Return a program's lower-case name: the last path part (either slash), without a launcher's suffix."""
    name = (word or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    for suffix in SUFFIXES:
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def names_of(words):
    """Return the program names a process goes by, from its executable and argument words (first words only)."""
    found = [program(word) for word in words[:1]]
    if found and found[0].split(".")[0] in RUNTIMES and len(words) > 1:  # `node .../claude-code/cli.js`, `node claude`
        found.append(program(words[1]))
        if "claude-code" in words[1].replace("\\", "/").split("/"):
            found.append("claude")
    return found


def agent_name(words):
    """Return the agent program among a process's names, else None."""
    return next((name for name in names_of(words) if name in AGENT_PROGRAMS), None)


def proc_read(pid):
    """Return (parent pid, [names]) from /proc, None when the process is gone; Unreadable when it cannot be read.

    Returns False when there is no /proc at all (macOS, Windows), so the caller tries another way.
    """
    if not os.path.isdir("/proc/self"):
        return False
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            data = handle.read(1 << 12)
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ESRCH):
            return None
        raise Unreadable(str(error)) from error
    head, sep, tail = data.rpartition(b")")  # the name may hold a ")" or a space: split on the last one
    fields = tail.split()
    if not sep or len(fields) < 2 or not fields[1].isdigit():
        raise Unreadable("the stat line is not readable")
    comm = head.partition(b"(")[2].decode("utf-8", "replace")
    words = [comm]
    for name in ("exe", "cmdline"):  # best effort: another user's process may hide them, comm is enough then
        try:
            if name == "exe":
                words.append(os.readlink(f"/proc/{pid}/exe"))
            else:
                with open(f"/proc/{pid}/cmdline", "rb") as handle:
                    words += [part.decode("utf-8", "replace") for part in handle.read(1 << 12).split(b"\0") if part]
        except OSError:
            continue
    named = agent_name(words[:1]) or agent_name(words[1:2]) or agent_name(words[2:])
    return int(fields[1]), [named or program(comm)]


def ps_output(arguments):
    """Return what `ps` prints for the arguments, "" when it knows no such process; Unreadable when it cannot run."""
    try:
        done = subprocess.run(["ps", *arguments], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise Unreadable(f"ps could not run: {error}") from error
    if done.returncode not in (0, 1):
        raise Unreadable(f"ps exited {done.returncode}")
    return done.stdout.strip()


def ps_read(pid):
    """Return (parent pid, [names]) from ps (macOS and other POSIX systems), None when gone, Unreadable otherwise."""
    line = ps_output(["-o", "ppid=", "-o", "comm=", "-p", str(int(pid))])
    if not line:
        return None
    parent, _, comm = line.partition(" ")
    if not parent.isdigit():
        raise Unreadable("ps printed no parent")
    words = [comm.strip()]
    if program(words[0]) in RUNTIMES:  # the agent's name is in its arguments, not in the program's
        words += ps_output(["-o", "args=", "-p", str(int(pid))]).split()[1:3]
    return int(parent), [agent_name(words) or program(comm)]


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


def reader():
    """Return the function that reads one process on this system: pid -> (parent pid, [names]), None when gone."""
    if os.name == "nt":
        table = windows_table()  # one snapshot for the whole walk

        def windows_read(pid):
            """Return one process from the snapshot, None when it is not in it."""
            if pid not in table:
                return None
            parent, exe = table[pid]
            words = [exe]
            if program(exe) in RUNTIMES:  # node.exe runs claude's script: its name is in the command line
                words = command_words(windows_command_line(pid))[:3] or [exe]
            return parent, [agent_name(words) or program(exe)]

        return windows_read

    def posix_read(pid):
        """Return one process from /proc, else from ps."""
        found = proc_read(pid)
        return ps_read(pid) if found is False else found

    return posix_read


INITIAL_PID_NAMESPACE = 4026531836  # PROC_PID_INIT_INO: the inode of the host's own PID namespace
INITIAL_USER_MAP = ("0", "0", "4294967295")  # /proc/self/uid_map of the host's own user namespace


def namespace_facts():
    """Return (this process's PID namespace inode, whether /proc/1's PID namespace link reads and differs from this
    process's, whether its user namespace is not the host's), or None where /proc has no namespaces to read."""
    if not os.path.isdir("/proc/self/ns"):
        return None
    try:
        mine = os.readlink("/proc/self/ns/pid")
        inode = int(mine.partition("[")[2].rstrip("]"))
    except (OSError, ValueError):
        raise Unreadable("this process's PID namespace cannot be read") from None
    try:
        differs = os.readlink("/proc/1/ns/pid") != mine
    except OSError:
        differs = False  # another user's init: a person's own terminal cannot read it, so it says nothing
    try:
        with open("/proc/self/uid_map", encoding="ascii") as handle:
            lines = [line.split() for line in handle.read().splitlines() if line.strip()]
    except (OSError, ValueError):
        raise Unreadable("this process's user namespace cannot be read") from None
    return inode, differs, lines != [list(INITIAL_USER_MAP)]


def namespace_hides():
    """Say whether a PID namespace hides this process's parents where its chain ends at pid 0 or 1: `unshare -pf` (an
    agent starts the step in a new PID namespace, so its parent reads as 0) as a person without privilege must also make
    a user namespace (`-U`). A host's own namespace, a container's (its own user namespace is the host's) and a
    person's terminal read as clear; a PID namespace that is not the host's and a user namespace that is not the host's,
    or a /proc/1 in another PID namespace, read as hiding, and a namespace that cannot be read does too."""
    facts = namespace_facts()
    if facts is None:
        return False
    inode, differs, own_user_space = facts
    return inode != INITIAL_PID_NAMESPACE and (differs or own_user_space)


def walk(read, start, hides=None):
    """Return ("agent", name) for the first agent among the ancestors from pid `start`, ("unreadable", pid) when a
    link cannot be read or the chain is too long or loops, and (None, None) when the chain ends with no agent. A chain
    that ends at pid 0 or 1 inside a namespace that hides the real parents (namespace_hides) is "unreadable"."""
    hides = namespace_hides if hides is None else hides

    def ended(at):
        """Return the end of a chain at pid 0 or 1: clear, or unreadable when a namespace hides what is above."""
        try:
            return ("unreadable", at) if hides() else (None, None)
        except Unreadable:
            return "unreadable", at

    pid, seen = start, set()
    for _ in range(MAX_HOPS):
        if pid <= 0:
            return ended(pid)
        if pid in seen:
            return "unreadable", pid
        seen.add(pid)
        try:
            found = read(pid)
        except Unreadable:
            return ended(pid) if pid <= 1 else ("unreadable", pid)
        if found is None:
            return None, None
        pid, names = found[0], found[1]
        agent = next((name for name in names if name in AGENT_PROGRAMS), None)
        if agent:
            return "agent", agent
    return "unreadable", pid


def signal(start=None, read=None):
    """Return the phrase that says an agent runs this process, else None: an agent among the ancestors, or a link that
    could not be read (never a pass). `start` and `read` are for tests; the defaults read this process's own parents."""
    try:
        kind, detail = walk(read or reader(), os.getppid() if start is None else start)
    except Unreadable as error:
        return f"its parent processes could not be read ({error})"
    if kind == "agent":
        return f"an agent, {detail}, is among its parent processes"
    if kind == "unreadable":
        return f"its parent process {detail} could not be read"
    return None
