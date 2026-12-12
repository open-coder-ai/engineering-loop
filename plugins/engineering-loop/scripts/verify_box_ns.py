"""The verify box's namespaces, mounts, inherited sockets, temp folder and clean-up watcher."""
import ctypes
import os
import select
import socket
import stat
import struct

import loop_paths
from verify_box_sys import libc

CLONE_NEWUSER, CLONE_NEWNET, CLONE_NEWNS = 0x10000000, 0x40000000, 0x00020000
MS_NOSUID, MS_NODEV, MS_BIND, MS_REC, MS_PRIVATE = 2, 4, 4096, 16384, 1 << 18
SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 1


def close_inherited_sockets():
    """Close every socket this process inherited above stdin, stdout and stderr: it may reach outside the box."""
    try:
        names = os.listdir("/proc/self/fd")
    except OSError:
        names = [str(number) for number in range(3, 1024)]
    for name in names:
        number = int(name)
        try:
            if number > 2 and stat.S_ISSOCK(os.fstat(number).st_mode):
                os.close(number)
        except OSError:
            continue  # gone, or the listing's own descriptor


def map_ids(uid, gid):
    """Map the user and group to themselves in the new user namespace (the only mapping an unprivileged user gets)."""
    for name, text in (("uid_map", f"{uid} {uid} 1"), ("setgroups", "deny"), ("gid_map", f"{gid} {gid} 1")):
        with open(f"/proc/self/{name}", "w", encoding="ascii") as handle:
            handle.write(text)


def unshare(flags):
    """Move this process into new namespaces of those kinds and map the user and group; raise OSError when refused."""
    uid, gid = os.getuid(), os.getgid()
    if libc().unshare(ctypes.c_int(flags)) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    map_ids(uid, gid)


def enter_private_network():
    """Move into a new user, network and mount namespace with only loopback, up; raise OSError when refused."""
    import fcntl  # here, not at the top: Windows has none, and available() must answer there
    unshare(CLONE_NEWUSER | CLONE_NEWNET | CLONE_NEWNS)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        request = struct.pack("16sh22x", b"lo", 0)
        flags = struct.unpack("16sh22x", fcntl.ioctl(probe, SIOCGIFFLAGS, request))[1]
        fcntl.ioctl(probe, SIOCSIFFLAGS, struct.pack("16sh22x", b"lo", flags | IFF_UP))


def mount(source, target, kind, flags, data=None):
    """Call mount(2); raise OSError when it is refused."""
    given = [item and item.encode() for item in (source, target, kind)]
    if libc().mount(*given, ctypes.c_ulong(flags), data and data.encode()) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def bind_over(folder, target):
    """Make folder appear at target, in this mount namespace only (its mounts stay out of the host's)."""
    mount(None, "/", None, MS_REC | MS_PRIVATE)
    mount(folder, target, None, MS_BIND)


def mount_tmpfs(target):
    """Show a new, empty tmpfs at target, in this mount namespace only; raise OSError when refused."""
    mount(None, "/", None, MS_REC | MS_PRIVATE)
    mount("tmpfs", target, "tmpfs", MS_NOSUID | MS_NODEV, "mode=1777")


def enter_mount_namespace():
    """Move into a new user and mount namespace (the network stays)."""
    unshare(CLONE_NEWUSER | CLONE_NEWNS)


def in_child(work):
    """Say whether work() runs here without an OSError, tried in a child process."""
    try:
        child = os.fork()
    except OSError:
        return False
    if child == 0:
        try:
            work()
        except BaseException:  # the child only reports; anything that stops it is a no
            os._exit(1)
        os._exit(0)
    _, status = os.waitpid(child, 0)
    return os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0


def private_tmp_works(target):
    """Say whether this process may show a folder at target in a mount namespace of its own."""
    return in_child(lambda: (enter_mount_namespace(), bind_over(target, target)))


def private_network_works():
    """Say whether a private network namespace with loopback up can be made here, tried in a child process."""
    return in_child(enter_private_network)


def clean_up_after(folder):
    """Fork a watcher that removes folder (and what is in it) once this process, which becomes the command, ends."""
    pid = os.getpid()
    if os.fork() != 0:
        return
    try:
        os.setsid()
        for name in os.listdir("/proc/self/fd"):  # holds nothing the caller waits on: no pipe, no socket
            try:
                os.close(int(name))
            except OSError:
                continue
        for number in range(3):
            os.open(os.devnull, os.O_RDWR)
        try:
            watch = select.poll()
            watch.register(os.pidfd_open(pid), select.POLLIN)
            watch.poll()
        except (AttributeError, OSError):
            while True:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                select.select([], [], [], 0.2)
        loop_paths.rmtree(folder, ignore_errors=True)
    finally:
        os._exit(0)


def private_temp(folder, java):
    """Point TMPDIR (and TMP, TEMP where set) at the box's own temp folder, and the JVM, which ignores them, if java."""
    os.environ["TMPDIR"] = folder
    for name in ("TMP", "TEMP"):
        if name in os.environ:
            os.environ[name] = folder
    if java:
        options = os.environ.get("JAVA_TOOL_OPTIONS", "")
        os.environ["JAVA_TOOL_OPTIONS"] = f"{options} -Djava.io.tmpdir={folder}".lstrip()
