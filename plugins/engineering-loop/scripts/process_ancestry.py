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
import subprocess
import time

from process_ancestry_ns import INITIAL_PID_NAMESPACE, namespace_facts  # noqa: F401
from process_ancestry_read import (  # noqa: F401
    Unreadable, command_words, real_parent, windows_command_line, windows_created, windows_table)

# the agents' own programs, as gate_agents.AGENTS names them; Cursor's editor is not one (its terminal is a person's):
# its agent is cursor-agent
AGENT_PROGRAMS = ("claude", "codex", "copilot", "cursor-agent", "droid", "gemini", "kimi", "opencode")
RUNTIMES = ("node", "nodejs", "bun", "deno", "python", "python3", "py", "pythonw")  # run an agent's script
SUFFIXES = (".exe", ".js", ".mjs", ".cjs", ".py")
MAX_HOPS = 64
CIRCLE = ("the line of parent processes runs in a circle: the system gave a finished program's number to a new one; "
          "run the step again")
WALKS, AGAIN_SECONDS = 3, 0.1  # walks of a chain that ends in a circle, and the wait between them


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


def reader():
    """Return the function that reads one process on this system: pid -> (parent pid, [names]), None when gone."""
    if os.name == "nt":
        table = windows_table()  # one snapshot for the whole walk

        def windows_read(pid):
            """Return one process from the snapshot, None when it is not in it."""
            if pid not in table:
                return None
            parent, exe = table[pid]
            if parent in table:
                parent = real_parent(parent, windows_created(pid), windows_created(parent))
            words = [exe]
            if program(exe) in RUNTIMES:  # node.exe runs claude's script: its name is in the command line
                try:
                    words = command_words(windows_command_line(pid))[:3] or [exe]
                except Unreadable as error:
                    raise Unreadable(f"{exe}: {error}") from error
            return parent, [agent_name(words) or program(exe)]

        return windows_read

    def posix_read(pid):
        """Return one process from /proc, else from ps."""
        found = proc_read(pid)
        return ps_read(pid) if found is False else found

    return posix_read


UNREADABLE_HINT = (" (if /proc is mounted with hidepid=1, a user cannot read a parent that another user owns, such as "
                   "sshd's, su's or sudo's: run the step from a shell whose parent processes you own, or as the "
                   "parent's user)")


def namespace_hides():
    """Say whether a namespace or a /proc of another kind hides this process's parents where its chain ends at pid 0
    or 1: `unshare -pf` (the parent reads as 0), a /proc that belongs to another PID namespace or has a mount over a
    process's entries, a user namespace that is not the host's (`unshare -U`: a person without privilege needs one for
    a PID namespace, and a container run rootless is one), or a PID namespace that is not the host's with a /proc/1 in
    another one. The host's own namespaces, a rootful container's (its users are the host's) and a person's terminal
    read as clear. A /proc that is not procfs, or a link that cannot be read, raises Unreadable (an agent's)."""
    facts = namespace_facts()
    if facts is None:
        return False
    inode, differs, own_user_space, foreign = facts
    return foreign or own_user_space or inode != INITIAL_PID_NAMESPACE and differs


def walk(read, start, hides=None, why=None):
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
            if why is not None:
                why.append(CIRCLE)
            return "unreadable", pid
        seen.add(pid)
        try:
            found = read(pid)
        except Unreadable as error:
            if why is not None:
                why.append(str(error))
            return ended(pid) if pid <= 1 else ("unreadable", pid)
        if found is None:
            return None, None
        pid, names = found[0], found[1]
        agent = next((name for name in names if name in AGENT_PROGRAMS), None)
        if agent:
            return "agent", agent
    if why is not None:
        why.append(f"the line of parent processes is longer than {MAX_HOPS}")
    return "unreadable", pid


def signal(start=None, read=None):
    """Return the phrase that says an agent runs this process, else None: an agent among the ancestors, or a link that
    could not be read (never a pass). `start` and `read` are for tests; the defaults read this process's own parents.

    A walk that ends in a circle holds a number reused since the snapshot, so it is made again on a fresh one, WALKS
    in all. Each walk is judged by the same rules; nothing else unreadable is tried again."""
    try:
        for left in reversed(range(WALKS)):
            why = []
            kind, detail = walk(read or reader(), os.getppid() if start is None else start, why=why)
            if read or not left or kind != "unreadable" or why[-1:] != [CIRCLE]:
                break
            time.sleep(AGAIN_SECONDS)
    except Unreadable as error:
        return f"its parent processes could not be read ({error})"
    if kind == "agent":
        return f"an agent, {detail}, is among its parent processes"
    if kind == "unreadable":
        reason = f" ({why[-1]})" if why else ""
        hint = UNREADABLE_HINT if os.path.isdir("/proc/self") else ""
        return f"its parent process {detail} could not be read{reason}{hint}"
    return None
