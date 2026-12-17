"""What the namespaces and the /proc of this process say about its parents (Linux): namespace_hides, in
process_ancestry.py, reads them where a chain ends at pid 0 or 1. Unreadable is raised, never a pass, when /proc is
not the kernel's procfs."""
import os
import re

from process_ancestry_read import Unreadable

INITIAL_PID_NAMESPACE = 4026531836  # PROC_PID_INIT_INO: the inode of the host's own PID namespace
PROCFS_MAGIC = 0x9FA0  # PROC_SUPER_MAGIC: statfs("/proc").f_type of the real procfs
INITIAL_USER_NAMESPACE = 4026531837  # the host's own user namespace
PER_PROCESS_MOUNT = re.compile(r"^/proc/(?:\d+|self|thread-self)(?:/|$)")  # a mount over a process's own entries


def procfs_is_real():
    """Raise Unreadable unless /proc is the kernel's procfs: a tmpfs or a bind mount made over it can hold any process
    table, so what it says of the parents would be whatever its maker wrote."""
    try:
        import ctypes
        import sys
        libc = ctypes.CDLL(None, use_errno=True)
        buffer = ctypes.create_string_buffer(256)
        if libc.statfs(b"/proc", buffer) != 0:
            raise Unreadable("/proc cannot be checked (statfs failed)")
        kind = int.from_bytes(buffer.raw[:ctypes.sizeof(ctypes.c_long)], sys.byteorder) & 0xFFFFFFFF
    except (OSError, AttributeError, ImportError, ValueError) as error:
        raise Unreadable(f"/proc cannot be checked ({error})") from error
    if kind != PROCFS_MAGIC:
        raise Unreadable("/proc is not the kernel's procfs")


def mounted_over_a_process():
    """Say whether /proc/self/mountinfo lists a mount over a process's own entries (/proc/<pid>, /proc/self, below
    them): where a file such as stat or an ns link is replaced. The mounts a container makes over /proc/sys, /proc/acpi
    and the like are not these."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as handle:
            points = [line.split()[4].replace("\\040", " ") for line in handle if len(line.split()) > 4]
    except OSError as error:
        raise Unreadable(f"/proc/self/mountinfo cannot be read ({error})") from error
    return any(PER_PROCESS_MOUNT.match(point) for point in points)


def namespace_facts():
    """Return (this process's PID namespace inode, whether /proc/1's PID namespace link reads and differs from this
    process's, whether its user namespace is not the host's, whether the /proc read here is not this process's own: it
    belongs to another PID namespace (`unshare -pf` with no new /proc: /proc/self is not getpid()) or has a mount over
    a process's entries), or None where /proc has no namespaces to read. Raises Unreadable unless /proc is the real
    procfs and its links read (stat, which reads the namespace's inode, not the text of a link a mount could fake)."""
    if not os.path.isdir("/proc/self/ns"):
        return None  # no namespaces to read (macOS, Windows): the reads of those systems say what they can
    procfs_is_real()
    try:
        mine = os.readlink("/proc/self/ns/pid")
        inode = os.stat("/proc/self/ns/pid").st_ino
        user = os.stat("/proc/self/ns/user").st_ino
        own, named = os.stat("/proc/self"), os.stat(f"/proc/{os.getpid()}")
        foreign = (own.st_ino, own.st_dev) != (named.st_ino, named.st_dev) or os.readlink("/proc/self") != str(
            os.getpid())
    except FileNotFoundError:
        foreign = True  # no /proc/<own pid>: this /proc is another PID namespace's
        inode, user, mine = 0, 0, ""
    except (OSError, ValueError):
        raise Unreadable("this process's namespaces cannot be read") from None
    try:
        differs = os.readlink("/proc/1/ns/pid") != mine
    except OSError:
        differs = False  # another user's init: a person's own terminal cannot read it, so it says nothing
    return inode, differs, user != INITIAL_USER_NAMESPACE, foreign or mounted_over_a_process()
