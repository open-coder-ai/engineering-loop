"""The verify box's Landlock and seccomp calls: the system call, the rights, the rules and the socket filter."""
import ctypes
import errno
import os
import platform
import stat
import struct

CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446  # the same number on every Linux architecture
VERSION_FLAG, PATH_BENEATH = 1, 1
EXECUTE, WRITE_FILE, READ_FILE, READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
REFER, TRUNCATE, IOCTL_DEV = 1 << 13, 1 << 14, 1 << 15
READ = EXECUTE | READ_FILE | READ_DIR
FILE_ONLY = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE | IOCTL_DEV  # the rights a rule on a file (not a folder) holds
BIND_TCP, CONNECT_TCP = 1, 2
SCOPE_ABSTRACT_UNIX, SCOPE_SIGNAL = 1, 2
PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 38, 22, 2
# For each machine, the system call conventions a program on it may use: seccomp's arch value, socket()'s number and
# socketcall()'s number (None where there is none). The second entry is the 32-bit one the kernel also runs.
# For each machine, the system call conventions a program on it may use: seccomp's arch value and the numbers of
# socket(), socketpair() and socketcall() (None where there is none). The second is the 32-bit one the kernel runs.
ARCHES = {"x86_64": ((0xC000003E, 41, 53, None), (0x40000003, 359, 360, 102)),
          "aarch64": ((0xC00000B7, 198, 199, None), (0x40000028, 281, 288, None))}
SYS_SOCKET, SYS_SOCKETPAIR = 1, 8  # socketcall()'s first argument; the rest is in memory seccomp cannot read
PAIR_TYPES = (1, 5)  # SOCK_STREAM, SOCK_SEQPACKET: a pair of these cannot be pointed at another socket
IO_URING_SETUP, X32_BIT = 425, 0x40000000  # io_uring can open sockets past seccomp; x32 calls carry this bit
AF_UNIX, AF_INET, AF_NETLINK, AF_INET6 = 1, 2, 16, 10
FAMILIES = {True: (AF_NETLINK, AF_INET, AF_INET6), False: (AF_NETLINK,)}  # by namespace or not; unix only by opt-in


class PathBeneath(ctypes.Structure):
    """struct landlock_path_beneath_attr (packed)."""
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


def libc():
    """Return the C library with errno kept, or raise OSError where there is none to load."""
    try:
        found = ctypes.CDLL(None, use_errno=True)
        found.syscall.restype = ctypes.c_long
        return found
    except (OSError, AttributeError) as error:
        raise OSError(errno.ENOSYS, f"no C library to call: {error}") from error


def call(number, *args):
    """Make a system call; return its result or raise OSError with its errno."""
    result = libc().syscall(ctypes.c_long(number), *args)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


def abi():
    """Return the kernel's Landlock ABI version (OSError when it has none)."""
    return call(CREATE_RULESET, None, ctypes.c_size_t(0), ctypes.c_uint32(VERSION_FLAG))


def handled(version):
    """Return the file rights Landlock knows at that ABI version: every one is denied unless a rule grants it."""
    rights = (1 << 13) - 1
    for bit, since in ((REFER, 2), (TRUNCATE, 3), (IOCTL_DEV, 5)):
        if version >= since:
            rights |= bit
    return rights


VENV_CFG_SIZE = 4096  # a pyvenv.cfg is a few lines; a bigger file is not one


def plain_config(info):
    """Say whether a stat result is a pyvenv.cfg the box may grant: a regular file with one name (a hard link could
    be a secret under another), small, owned by this user or root."""
    owner = not hasattr(os, "getuid") or info.st_uid in (os.getuid(), 0)
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= VENV_CFG_SIZE and owner


def restrict(rules, version, stop_tcp, pinned=None):
    """Apply Landlock with those rules to this process: file rights always, TCP when stop_tcp; raise OSError.

    A rule is made from the descriptor opened here (never through a link: O_NOFOLLOW). A path in pinned ({path: (st_dev,
    st_ino)}) must still be that plain file when opened, else OSError: a swap after the look is refused."""
    net = BIND_TCP | CONNECT_TCP if stop_tcp else 0
    scoped = SCOPE_ABSTRACT_UNIX | SCOPE_SIGNAL if version >= 6 else 0
    fields = struct.pack("QQQ", handled(version), net, scoped)[:24 if version >= 6 else 16]
    attr = ctypes.create_string_buffer(fields, len(fields))
    ruleset = call(CREATE_RULESET, attr, ctypes.c_size_t(len(fields)), ctypes.c_uint32(0))
    try:
        for path, rights in rules:
            folder = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
            try:
                info = os.fstat(folder)
                if path in (pinned or {}) and not (plain_config(info) and (info.st_dev, info.st_ino) == pinned[path]):
                    raise OSError(errno.EPERM, f"{path} is no longer the plain file that was looked at")
                allowed = rights if stat.S_ISDIR(info.st_mode) else rights & FILE_ONLY
                rule = PathBeneath(allowed, folder)
                call(ADD_RULE, ctypes.c_int(ruleset), ctypes.c_int(PATH_BENEATH), ctypes.byref(rule),
                     ctypes.c_uint32(0))
            finally:
                os.close(folder)
        if libc().prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        call(RESTRICT_SELF, ctypes.c_int(ruleset), ctypes.c_uint32(0))
    finally:
        os.close(ruleset)


class SockFilter(ctypes.Structure):
    """struct sock_filter: one BPF instruction."""
    _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8), ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]



class SockFprog(ctypes.Structure):
    """struct sock_fprog: a BPF program."""
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(SockFilter))]


def assemble(items):
    """Return BPF (code, jt, jf, k) tuples from items whose jumps may name a label; a label is ("label", name)."""
    where, count = {}, 0
    for item in items:
        if item[0] == "label":
            where[item[1]] = count
        else:
            count += 1
    program = []
    for item in items:
        if item[0] != "label":
            code, true, false, value = item
            here = len(program) + 1
            program.append((code, where[true] - here if isinstance(true, str) else true,
                            where[false] - here if isinstance(false, str) else false, value))
    return program


def seccomp_program(conventions, families, any_pair=False):
    """Return the BPF program as (code, jt, jf, k) tuples.

    For each calling convention (the machine's own and its 32-bit one): io_uring_setup and x32 calls fail with ENOSYS;
    socket() of a family not in families fails with EACCES, and so does socketcall(SYS_SOCKET), whose family seccomp
    cannot see. Unless any_pair, socketpair() of a type other than stream or seqpacket (a datagram end can send to
    any socket file) fails with EACCES, and so does socketcall(SYS_SOCKETPAIR). An unknown convention's calls fail
    with ENOSYS; everything else is allowed.
    """
    load, equal, at_least, give, mask = 0x20, 0x15, 0x35, 0x06, 0x54
    items = [(load, 0, 0, 4)]
    items += [(equal, f"arch{index}", 0, arch) for index, (arch, *_) in enumerate(conventions)]
    items += [(give, 0, 0, 0x00050000 | errno.ENOSYS)]
    for index, (_, socket_number, pair_number, socketcall) in enumerate(conventions):
        items += [("label", f"arch{index}"), (load, 0, 0, 0), (at_least, "nosys", 0, X32_BIT),
                  (equal, "nosys", 0, IO_URING_SETUP)]
        if socketcall is not None:
            items += [(equal, 0, f"plain{index}", socketcall), (load, 0, 0, 16), (equal, "refuse", 0, SYS_SOCKET)]
            items += [(equal, "allow" if any_pair else "refuse", "allow", SYS_SOCKETPAIR)]
            items += [("label", f"plain{index}"), (load, 0, 0, 0)]
        if not any_pair:
            items += [(equal, 0, f"socket{index}", pair_number), (load, 0, 0, 24), (mask, 0, 0, 0xF)]
            items += [(equal, "allow", 0, kind) for kind in PAIR_TYPES] + [(give, 0, 0, 0x00050000 | errno.EACCES)]
            items += [("label", f"socket{index}"), (load, 0, 0, 0)]
        items += [(equal, 0, "allow", socket_number), (load, 0, 0, 16)]
        items += [(equal, "allow", 0, family) for family in families]
        items += [(give, 0, 0, 0x00050000 | errno.EACCES)]
    items += [("label", "refuse"), (give, 0, 0, 0x00050000 | errno.EACCES), ("label", "nosys"),
              (give, 0, 0, 0x00050000 | errno.ENOSYS), ("label", "allow"), (give, 0, 0, 0x7FFF0000)]
    return assemble(items)


def filter_sockets(families, any_pair=False):
    """Install the seccomp filter (no_new_privs is already set); raise OSError where it cannot be."""
    found = ARCHES.get(platform.machine())
    if found is None:
        raise OSError(errno.EOPNOTSUPP, f"no seccomp filter written for {platform.machine()}")
    program = seccomp_program(found, families, any_pair)
    instructions = (SockFilter * len(program))(*[SockFilter(*item) for item in program])
    if libc().prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(SockFprog(len(program), instructions)), 0,
                    0) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
