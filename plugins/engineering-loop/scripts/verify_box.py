"""Run one command in the verify box, then become it: Linux with Landlock only; elsewhere the command runs unboxed.

The box stops network to anything outside the machine, writes outside the checkout, the temp folder and /dev, reads
of the home folder except the tool caches verify_box.json lists, and signals to processes outside it (Landlock ABI 6
and later). One line on stderr names what it does not stop, for the form and ABI in use. The policy is in
verify_box.json.
"""
import argparse
import ctypes
import errno
import json
import os
import platform
import socket
import stat
import struct
import subprocess
import sys
import tempfile

from loop_md import console_replace

POLICY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_box.json")
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446  # the same number on every Linux architecture
VERSION_FLAG, PATH_BENEATH = 1, 1
NEEDED_ABI = 4  # Landlock's TCP rule came with ABI 4; a box that cannot stop TCP is no box (D2)
EXECUTE, WRITE_FILE, READ_FILE, READ_DIR = 1 << 0, 1 << 1, 1 << 2, 1 << 3
REFER, TRUNCATE, IOCTL_DEV = 1 << 13, 1 << 14, 1 << 15
READ = EXECUTE | READ_FILE | READ_DIR
FILE_ONLY = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE | IOCTL_DEV  # the rights a rule on a file (not a folder) holds
BIND_TCP, CONNECT_TCP = 1, 2
SCOPE_ABSTRACT_UNIX, SCOPE_SIGNAL = 1, 2
CLONE_NEWUSER, CLONE_NEWNET = 0x10000000, 0x40000000
PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 38, 22, 2
SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 1
# For each machine, the system call conventions a program on it may use: seccomp's arch value, socket()'s number and
# socketcall()'s number (None where there is none). The second entry is the 32-bit one the kernel also runs.
ARCHES = {"x86_64": ((0xC000003E, 41, None), (0x40000003, 359, 102)),
          "aarch64": ((0xC00000B7, 198, None), (0x40000028, 281, None))}
SYS_SOCKET = 1  # socketcall()'s first argument for socket(); its family is in memory seccomp cannot read
IO_URING_SETUP, X32_BIT = 425, 0x40000000  # io_uring can open sockets past seccomp; x32 calls carry this bit
AF_UNIX, AF_INET, AF_NETLINK, AF_INET6 = 1, 2, 16, 10
FAMILIES = {True: (AF_NETLINK, AF_INET, AF_INET6), False: (AF_NETLINK,)}  # by namespace or not; unix only by opt-in
PREFIX = "verify box: "


class Unsafe(Exception):
    """The box would grant a listed secret folder: it does not start (cannot check)."""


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


REASONS = {errno.ENOSYS: "this kernel has no Landlock system call", errno.EOPNOTSUPP: "Landlock is turned off in this "
           "kernel", errno.EPERM: "the Landlock system call is refused here (a container's seccomp filter)"}


def available():
    """Return (True, "") when the box can run here, else (False, a one-line reason)."""
    if not sys.platform.startswith("linux"):
        return False, f"Landlock is Linux only and this is {sys.platform}"
    try:
        version = abi()
    except OSError as error:
        return False, REASONS.get(error.errno, f"Landlock cannot be asked for its version: {error.strerror}")
    if version < NEEDED_ABI:
        return False, f"this kernel's Landlock (ABI {version}) cannot stop TCP; ABI {NEEDED_ABI} or later is needed"
    return True, ""


def handled(version):
    """Return the file rights Landlock knows at that ABI version: every one is denied unless a rule grants it."""
    rights = (1 << 13) - 1
    for bit, since in ((REFER, 2), (TRUNCATE, 3), (IOCTL_DEV, 5)):
        if version >= since:
            rights |= bit
    return rights


def load_policy(path=None):
    """Return the policy file's data (verify_box.json unless another path is given)."""
    with open(path or POLICY, encoding="utf-8") as handle:
        return json.load(handle)


def inside(path, folder):
    """Say whether path is folder or lies under it (both resolved)."""
    return os.path.commonpath([path, folder]) == folder


def grants(checkout, policy, home, version):
    """Return [(folder, rights)] for the folders that exist: system and cache folders, then checkout, temp and /dev.

    A cache folder that resolves to one holding a listed secret, or into one, is left out (a link can point anywhere).
    """
    everything = handled(version)
    secrets = [os.path.realpath(os.path.join(home, path)) for path in policy["secrets"]]
    found = [(entry["path"], READ) for entry in policy["system_read"]]
    for key, rights in (("home_read", READ), ("home_write", everything)):
        for entry in policy[key]:
            path = os.path.realpath(os.path.join(home, entry["path"]))
            if not any(inside(secret, path) or inside(path, secret) for secret in secrets):
                found.append((path, rights))
    found += [(path, READ) for path in git_global_files(secrets)]
    temp = os.path.realpath(tempfile.gettempdir())
    if inside(temp, home) and temp != home and os.path.relpath(temp, home).startswith("."):
        raise Unsafe(f"the temp folder {temp} lies in a hidden folder of the home folder, where tools keep credentials")
    for folder in (os.path.realpath(checkout), temp):
        for secret in secrets if not inside(home, folder) else ():  # a home inside it: refusal() says not available
            if inside(secret, folder) or inside(folder, secret):
                raise Unsafe(f"{folder} holds or lies in the secret {secret}, and the box would grant it")
        found.append((folder, everything))
    found.append(("/dev", everything))
    return [(os.path.realpath(path), rights) for path, rights in found if os.path.exists(path)]


def git_global_files(secrets):
    """Return the global ignore and attributes files ~/.gitconfig names (git's own default places are in the policy),
    read before the box is on, leaving out any that is or lies in a listed secret. Without git: none."""
    found = []
    for key in ("core.excludesFile", "core.attributesFile"):
        try:
            done = subprocess.run(["git", "config", "--global", "--path", "--get", key], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            return found
        path = os.path.realpath(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else ""
        if path and os.path.isfile(path) and not any(inside(path, secret) for secret in secrets):
            found.append(path)
    return found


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


def refusal(rules, home):
    """Return why the box cannot keep the home folder out (a granted folder holds it), or ""."""
    for folder, _ in rules:
        if inside(home, folder):
            return f"the home folder {home} is inside {folder}, which the box grants, so the box cannot keep it out"
    return ""


def enter_private_network():
    """Move into a new user and network namespace with only loopback, up; raise OSError when refused."""
    import fcntl  # here, not at the top: Windows has none, and available() must answer there
    uid, gid = os.getuid(), os.getgid()
    if libc().unshare(ctypes.c_int(CLONE_NEWUSER | CLONE_NEWNET)) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    for name, text in (("uid_map", f"{uid} {uid} 1"), ("setgroups", "deny"), ("gid_map", f"{gid} {gid} 1")):
        with open(f"/proc/self/{name}", "w", encoding="ascii") as handle:
            handle.write(text)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        request = struct.pack("16sh22x", b"lo", 0)
        flags = struct.unpack("16sh22x", fcntl.ioctl(probe, SIOCGIFFLAGS, request))[1]
        fcntl.ioctl(probe, SIOCSIFFLAGS, struct.pack("16sh22x", b"lo", flags | IFF_UP))


def private_network_works():
    """Say whether a private network namespace with loopback up can be made here, tried in a child process."""
    try:
        child = os.fork()
    except OSError:
        return False
    if child == 0:
        try:
            enter_private_network()
        except BaseException:  # the child only reports; anything that stops it is a no
            os._exit(1)
        os._exit(0)
    _, status = os.waitpid(child, 0)
    return os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0


def restrict(rules, version, stop_tcp):
    """Apply Landlock with those rules to this process: file rights always, TCP when stop_tcp; raise OSError."""
    net = BIND_TCP | CONNECT_TCP if stop_tcp else 0
    scoped = SCOPE_ABSTRACT_UNIX | SCOPE_SIGNAL if version >= 6 else 0
    fields = struct.pack("QQQ", handled(version), net, scoped)[:24 if version >= 6 else 16]
    attr = ctypes.create_string_buffer(fields, len(fields))
    ruleset = call(CREATE_RULESET, attr, ctypes.c_size_t(len(fields)), ctypes.c_uint32(0))
    try:
        for path, rights in rules:
            folder = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                allowed = rights if os.path.isdir(path) else rights & FILE_ONLY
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


def seccomp_program(conventions, families):
    """Return the BPF program as (code, jt, jf, k) tuples.

    For each calling convention (the machine's own and its 32-bit one): io_uring_setup and x32 calls fail with ENOSYS;
    socket() of a family not in families fails with EACCES, and so does socketcall(SYS_SOCKET), whose family seccomp
    cannot see. Everything else, socketpair() included, is allowed. An unknown convention's calls fail with ENOSYS.
    """
    load, equal, at_least, give = 0x20, 0x15, 0x35, 0x06
    items = [(load, 0, 0, 4)]
    items += [(equal, f"arch{index}", 0, arch) for index, (arch, _, _) in enumerate(conventions)]
    items += [(give, 0, 0, 0x00050000 | errno.ENOSYS)]
    for index, (_, socket_number, socketcall) in enumerate(conventions):
        items += [("label", f"arch{index}"), (load, 0, 0, 0), (at_least, "nosys", 0, X32_BIT),
                  (equal, "nosys", 0, IO_URING_SETUP)]
        if socketcall is not None:
            items += [(equal, 0, 2, socketcall), (load, 0, 0, 16), (equal, "refuse", "allow", SYS_SOCKET),
                      (load, 0, 0, 0)]
        items += [(equal, 0, "allow", socket_number), (load, 0, 0, 16)]
        items += [(equal, "allow", 0, family) for family in families]
        items += [(give, 0, 0, 0x00050000 | errno.EACCES)]
    items += [("label", "refuse"), (give, 0, 0, 0x00050000 | errno.EACCES), ("label", "nosys"),
              (give, 0, 0, 0x00050000 | errno.ENOSYS), ("label", "allow"), (give, 0, 0, 0x7FFF0000)]
    return assemble(items)


def filter_sockets(families):
    """Install the seccomp filter (no_new_privs is already set); raise OSError where it cannot be."""
    found = ARCHES.get(platform.machine())
    if found is None:
        raise OSError(errno.EOPNOTSUPP, f"no seccomp filter written for {platform.machine()}")
    program = seccomp_program(found, families)
    instructions = (SockFilter * len(program))(*[SockFilter(*item) for item in program])
    if libc().prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ctypes.byref(SockFprog(len(program), instructions)), 0,
                    0) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def not_stopped(namespace, version, filtered, unix=False):
    """Return what the box does not stop, for its network form, Landlock ABI, whether the socket filter is on and
    whether unix sockets were allowed (--allow-unix-sockets)."""
    open_unix = unix or not filtered
    found = ["reading ~/.gitconfig (read-only; credential stores stay hidden)",
             "reading /proc/<pid>/cmdline and status of the user's other processes"]
    if open_unix:
        found.insert(0, "unix sockets: connecting to socket files outside the box (pathname sockets), and any socket "
                        "a process outside hands over one of them")
    if version < 6:
        found.append("signals to the user's other processes")
        if open_unix and not namespace:
            found.append("abstract unix sockets outside the box")
    if not filtered:
        found.append("vsock and other non-IP sockets (unmeasured)" if namespace else
                     "network sockets other than TCP: UDP, MPTCP, ICMP, vsock")
    return found


def line(namespace, version, filtered, unix=False):
    """Return the one line the box prints when it is on."""
    if namespace:
        form = "private network, loopback works"
    elif filtered:
        form = "every IP socket refused, loopback (127.0.0.1) included"
    else:
        form = "Landlock's TCP rule, loopback (127.0.0.1) TCP included"
    sockets = "; new unix sockets refused (socketpair works)" if filtered and not unix else ""
    missing = "; ".join(not_stopped(namespace, version, filtered, unix))
    return f"{PREFIX}on ({form}{sockets}; Landlock ABI {version}); not stopped: {missing}"


def enter(checkout, policy=None, unix=False):
    """Put this process in the box; return the lines to print.

    Network: a private namespace whose loopback is up; where that is refused, every IP socket is refused (seccomp)
    and Landlock's TCP rule holds too. Files and signals: Landlock. When the box is not available nothing changes and
    one line says so. New unix sockets are refused unless unix is true (socketpair always works); sockets inherited
    above stderr are closed. Raises Unsafe when the checkout or the temp folder overlaps a listed secret, or the temp
    folder lies in a hidden folder of the home folder.
    """
    _, reason = available()
    if reason:
        return [f"{PREFIX}not available ({reason}); the command ran without it"]
    home, version = os.path.realpath(os.path.expanduser("~")), abi()
    rules = grants(os.path.realpath(checkout), load_policy() if policy is None else policy, home, version)
    reason = refusal(rules, home)
    if reason:
        return [f"{PREFIX}not available ({reason}); the command ran without it"]
    close_inherited_sockets()
    namespace = private_network_works()
    if namespace:
        enter_private_network()
    restrict(rules, version, stop_tcp=not namespace)
    try:
        filter_sockets(FAMILIES[namespace] + ((AF_UNIX,) if unix else ()))
        filtered = True
    except OSError:
        filtered = False
    return [line(namespace, version, filtered, unix)]


def main(argv=None):
    """Enter the box in the checkout and replace this process with the command."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkout", default=".", help="the folder the command may write in (default: here)")
    parser.add_argument("--allow-unix-sockets", action="store_true",
                        help="let the command create unix sockets (only from a preflight line a person approved)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    words = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not words:
        parser.error("name the command to run")
    if not os.path.isdir(args.checkout):
        parser.error(f"{args.checkout} is not a folder")
    try:
        lines = enter(args.checkout, unix=args.allow_unix_sockets)
    except Unsafe as error:
        print(f"error: cannot check: the verify box will not start: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"error: cannot check: the verify box could not be set up: {error}", file=sys.stderr)
        return 2
    for line in lines:
        print(line, file=sys.stderr)
    sys.stderr.flush()
    try:
        os.execvp(words[0], words)
    except OSError as error:
        print(f"error: {words[0]} could not start: {error.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
