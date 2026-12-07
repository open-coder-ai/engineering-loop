"""Run one command in the verify box, then become it: Linux with Landlock only; elsewhere the command runs unboxed.

The box stops network to anything outside the machine, writes outside the checkout, the temp folder and /dev, and
reads of the home folder except the tool caches verify_box.json lists. The policy is in verify_box.json.
"""
import argparse
import ctypes
import errno
import json
import os
import socket
import struct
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
SCOPE_ABSTRACT_UNIX = 1
CLONE_NEWUSER, CLONE_NEWNET = 0x10000000, 0x40000000
PR_SET_NO_NEW_PRIVS = 38
SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 1
LOOPBACK_STOPPED = ("verify box: the network is stopped by Landlock's TCP rule, so TCP to loopback (127.0.0.1) is "
                    "stopped too, and UDP is not stopped")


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
    found += [(folder, everything) for folder in (checkout, tempfile.gettempdir(), "/dev")]
    return [(os.path.realpath(path), rights) for path, rights in found if os.path.exists(path)]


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
    scoped = SCOPE_ABSTRACT_UNIX if version >= 6 else 0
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


def enter(checkout, policy=None):
    """Put this process in the box; return the lines to print (empty when all went as designed).

    Network: a private namespace whose loopback is up; where that is refused, Landlock's TCP rule (which stops
    loopback too, and says so). Files: Landlock. When the box is not available nothing changes and one line says so.
    """
    _, reason = available()
    if reason:
        return [f"verify box: not available ({reason}); the command ran without it"]
    home, version = os.path.realpath(os.path.expanduser("~")), abi()
    rules = grants(os.path.realpath(checkout), load_policy() if policy is None else policy, home, version)
    reason = refusal(rules, home)
    if reason:
        return [f"verify box: not available ({reason}); the command ran without it"]
    namespace = private_network_works()
    if namespace:
        enter_private_network()
    restrict(rules, version, stop_tcp=not namespace)
    return [] if namespace else [LOOPBACK_STOPPED]


def main(argv=None):
    """Enter the box in the checkout and replace this process with the command."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkout", default=".", help="the folder the command may write in (default: here)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    words = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not words:
        parser.error("name the command to run")
    if not os.path.isdir(args.checkout):
        parser.error(f"{args.checkout} is not a folder")
    try:
        lines = enter(args.checkout)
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
