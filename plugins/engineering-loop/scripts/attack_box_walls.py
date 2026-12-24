"""The attack box's own walls, over the verify box's: sized temporary file systems and one more seccomp filter."""
import ctypes
import errno
import os
import platform
import shutil
import tempfile

import verify_box_ns
from verify_box_sys import PR_SET_SECCOMP, SECCOMP_MODE_FILTER, SockFilter, SockFprog, assemble, libc

# for each machine: seccomp's arch value, the calls refused outright, and unshare, clone, clone3
CALLS = {
    "x86_64": (0xC000003E, {"setns": 308, "keyctl": 250, "add_key": 248, "request_key": 249, "memfd_create": 319,
                            "shmget": 29}, 272, 56, 435),
    "aarch64": (0xC00000B7, {"setns": 268, "keyctl": 219, "add_key": 217, "request_key": 218, "memfd_create": 279,
                             "shmget": 194}, 97, 220, 435),
}
# mount, cgroup, UTS, IPC, user, process and network namespaces; time's flag is a signal number inside clone
NAMESPACES, TIME_NAMESPACE = 0x00020000 | 0x7E000000, 0x00000080
INODES = 262144


def refusals(machine=None):
    """Return the filter as BPF tuples; raise OSError on a machine it is not written for.

    New namespaces fail with EPERM; clone3, whose flags the filter cannot read, with ENOSYS so that the C library
    falls back to clone; the keyring calls, and the two that hold memory no process shows, with EPERM. Calls of
    another convention (32-bit) fail with ENOSYS.
    """
    found = CALLS.get(machine or platform.machine())
    if found is None:
        raise OSError(errno.EOPNOTSUPP, f"no namespace filter written for {machine or platform.machine()}")
    arch, outright, unshare, clone, clone3 = found
    load, equal, any_bit, give = 0x20, 0x15, 0x45, 0x06
    items = [(load, 0, 0, 4), (equal, 0, "nosys", arch), (load, 0, 0, 0)]
    items += [(equal, "refuse", 0, number) for number in outright.values()]
    items += [(equal, "nosys", 0, clone3), (equal, "unshare", 0, unshare), (equal, "clone", "allow", clone)]
    items += [("label", "unshare"), (load, 0, 0, 16), (any_bit, "refuse", "allow", NAMESPACES | TIME_NAMESPACE)]
    items += [("label", "clone"), (load, 0, 0, 16), (any_bit, "refuse", "allow", NAMESPACES)]
    items += [("label", "refuse"), (give, 0, 0, 0x00050000 | errno.EPERM), ("label", "nosys"),
              (give, 0, 0, 0x00050000 | errno.ENOSYS), ("label", "allow"), (give, 0, 0, 0x7FFF0000)]
    return assemble(items)


def refuse_calls():
    """Install the filter (no_new_privs is already set); raise OSError where it cannot be."""
    program = refusals()
    instructions = (SockFilter * len(program))(*[SockFilter(*item) for item in program])
    if libc().prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(SockFprog(len(program), instructions)), 0,
                    0) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def sized(target, size):
    """Show a new, empty tmpfs of at most size bytes at target."""
    verify_box_ns.mount("tmpfs", target, "tmpfs", verify_box_ns.MS_NOSUID | verify_box_ns.MS_NODEV,
                        f"mode=1777,size={size},nr_inodes={INODES}")


def size_scratch(scratch, size):
    """Put the scratch folder's content on a tmpfs of at most size bytes, shown at the same path."""
    verify_box_ns.mount(None, "/", None, verify_box_ns.MS_REC | verify_box_ns.MS_PRIVATE)
    held = tempfile.mkdtemp(prefix=".sized-", dir=scratch)
    sized(held, size)
    for name in ("copy", "tmp", "home"):
        shutil.copytree(os.path.join(scratch, name), os.path.join(held, name), symlinks=True)
    verify_box_ns.mount(held, scratch, None, verify_box_ns.MS_BIND)


def size_shared_memory(box, size):
    """Make the verify box's own /dev/shm mount a sized one, in this process only."""
    def mount_sized(target):
        verify_box_ns.mount(None, "/", None, verify_box_ns.MS_REC | verify_box_ns.MS_PRIVATE)
        sized(target, size)
    box.mount_tmpfs = mount_sized
