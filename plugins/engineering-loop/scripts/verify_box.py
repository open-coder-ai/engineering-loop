"""Run one command in the verify box, then become it: Linux with Landlock only; elsewhere the command runs unboxed.

The box stops network to anything outside the machine, writes outside the checkout, the temp folder and /dev, reads
of the home folder except the tool caches verify_box.json lists, and signals to processes outside it (Landlock ABI 6
and later). One line on stderr names what it does not stop, for the form and ABI in use. The policy is in
verify_box.json.

Limits not on that line: for a caller that is root, capabilities are not dropped and Landlock is the only guard; on
Landlock ABI below 6 a boxed command can signal the process that removes the temp folder afterwards, so the folder
may stay; a daemon that outlives the command loses its temp folder (and its /tmp) when the command ends.

A PATH folder below the home folder is read and run from only after a look through it (SCAN_DEPTH levels, SCAN_ENTRIES
entries): a folder with a secret-like name, or a file with one that does not start like a program, or a key file by
suffix, or a name in verify_box.json, keeps it out. What that look does not see: a secret under another name, a
credential that starts like a program (a #! line naming a path, or a valid ELF or Mach-O header), and
anything below the depth (such a folder is refused, not read) or added after the look (the box is set up once,
before the command). A link is judged by the file it points to; a folder name only by whole words.
"""
import argparse
import ctypes
import errno
import json
import os
import platform
import re
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile

import loop_paths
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
CLONE_NEWUSER, CLONE_NEWNET, CLONE_NEWNS = 0x10000000, 0x40000000, 0x00020000
MS_NOSUID, MS_NODEV, MS_BIND, MS_REC, MS_PRIVATE = 2, 4, 4096, 16384, 1 << 18
PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER = 38, 22, 2
SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 1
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


def check_places(checkout, temp, home, secrets):
    """Raise Unsafe when the checkout or the temp folder is, holds or lies in a listed secret, or the temp folder
    lies in a hidden folder of the home folder (both resolved)."""
    if inside(temp, home) and temp != home and os.path.relpath(temp, home).startswith("."):
        raise Unsafe(f"the temp folder {temp} lies in a hidden folder of the home folder, where tools keep credentials")
    for folder in (checkout, temp):
        for secret in secrets if not inside(home, folder) else ():  # a home inside it: refusal() says not available
            if inside(secret, folder) or inside(folder, secret):
                raise Unsafe(f"{folder} holds or lies in the secret {secret}, and the box would grant it")


SCAN_DEPTH, SCAN_ENTRIES = 4, 2000  # how deep and how many entries a PATH folder is looked through for secrets
SECRET_LIKE = ("cred", "token", "secret", "passw", "apikey", "api_key")  # in a file name: a secret, unless a program
SECRET_PARTS = {"secret", "secrets", "cred", "creds", "credential", "credentials", "token", "tokens", "password",
                "passwords", "passwd", "passphrase", "apikey"}  # a folder name counts only as whole words of these
KEY_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore")
SCRIPT_START = re.compile(rb"#![ \t]*/[\w.+-]")  # a script: the interpreter is a path


def starts_like_program(head):
    """Say whether the first bytes are a script's #! line with an interpreter path or a valid ELF or Mach-O header."""
    if SCRIPT_START.match(head):
        return True
    if head[:4] == b"\x7fELF":
        return len(head) >= 7 and head[4] in (1, 2) and head[5] in (1, 2) and head[6] == 1  # class, data, version
    return head[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf")


def is_program(path):
    """Say whether a file, or the file a link points to, starts like a program: 16 bytes read without blocking."""
    try:
        handle = os.open(os.path.realpath(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        return stat.S_ISREG(os.fstat(handle).st_mode) and starts_like_program(os.read(handle, 16))
    except OSError:
        return False
    finally:
        os.close(handle)


def secret_like(name, isdir):
    """Say whether a name looks like a secret: a folder by whole words (jsonwebtoken is no hit), a file by any part."""
    low = name.lower()
    if isdir:
        return any(part in SECRET_PARTS for part in re.split(r"[^a-z0-9]+", low))
    return any(word in low for word in SECRET_LIKE)


def holds_secret(folder, words, names, depth=SCAN_DEPTH):
    """Return what in folder looks like a secret, else "". Looked through to a depth and SCAN_ENTRIES entries, whatever
    the execute bits: an entry denied() refuses, a .env file, a key file (by suffix), a folder or a file that is no
    program (a script or binary) with a secret-like word in its name; or too much to look through (more entries, or a
    folder deeper than the depth)."""
    left = SCAN_ENTRIES
    pending = [(folder, depth)]
    while pending:
        here, level = pending.pop()
        try:
            with os.scandir(here) as found:
                entries = []
                for entry in found:
                    left -= 1
                    if left < 0:
                        return f"more than {SCAN_ENTRIES} entries to look through"
                    entries.append(entry)
        except OSError as error:
            return f"{here} cannot be read ({error.strerror})"
        for entry in entries:
            low = entry.name.lower()
            path = os.path.join(here, entry.name)
            if (low in names or low.lstrip(".") in words or low == ".env" or low.startswith(".env.")
                    or low.endswith(KEY_SUFFIXES)):
                return path
            isdir = entry.is_dir(follow_symlinks=False)
            if secret_like(entry.name, isdir) and (isdir or not is_program(path)):
                return path
            if isdir:
                if level <= 1:
                    return f"{path} lies deeper than {SCAN_DEPTH} levels"
                pending.append((path, level - 1))
    return ""


def path_folders(home, secrets, path_env, words, names, granted=()):
    """Return (folders, notes) for PATH (a string): the folders below the home folder that the box may read and run
    from, and one note for each it will not (a listed secret in it or around it, a secret-like entry in it). A folder
    the policy already grants (granted) is left to it."""
    found, notes = [], []
    parents = {os.path.dirname(secret) for secret in secrets if os.path.dirname(secret) != home}
    for entry in path_env.split(os.pathsep):
        folder = os.path.realpath(entry) if os.path.isabs(entry) else ""
        if not (folder and folder != home and inside(folder, home) and os.path.isdir(folder)) or folder in found:
            continue
        if any(inside(folder, base) for base in granted):
            continue
        why = ""
        if any(inside(secret, folder) or inside(folder, secret) for secret in secrets):
            why = "it is or holds a listed secret"
        elif any(inside(folder, parent) for parent in parents):
            why = "it lies in a folder that holds credentials"
        else:
            hit = holds_secret(folder, words, names)
            why = f"it holds {shown(hit, home) if hit.startswith(os.sep) else hit}" if hit else ""
        if why:
            notes.append(f"{PREFIX}PATH folder {shown(folder, home)} is not granted ({why}): a program in it will not "
                         "run in the box")
        else:
            found.append(folder)
    return found, notes


def grants(checkout, policy, home, version, git=None, temp=None, path_dirs=()):
    """Return [(folder, rights)] for the folders that exist: system and cache folders, then checkout, temp and /dev.

    A cache folder that resolves to one holding a listed secret, or into one, is left out (a link can point anywhere).
    The temp folder is the system's unless one is given (the box gives its own, made in it). The path_dirs (the
    vetted PATH folders under the home folder, from path_folders) are read and run from.
    """
    everything = handled(version)
    secrets = [os.path.realpath(os.path.join(home, path)) for path in policy["secrets"]]
    found = [(entry["path"], READ) for entry in policy["system_read"]]
    for key, rights in (("home_read", READ), ("home_write", everything)):
        for entry in policy[key]:
            path = os.path.realpath(os.path.join(home, entry["path"]))
            if not any(inside(secret, path) or inside(path, secret) for secret in secrets):
                found.append((path, rights))
    if git is None:
        git = git_files(checkout, home, secrets, policy["secret_words"], policy["secret_names"])[0]
    found += [(folder, READ) for folder in git + list(path_dirs)]
    temp = os.path.realpath(temp or tempfile.gettempdir())
    check_places(os.path.realpath(checkout), temp, home, secrets)
    found += [(os.path.realpath(checkout), everything), (temp, everything), ("/dev", everything)]
    return [(os.path.realpath(path), rights) for path, rights in found if os.path.exists(path)]


def git_output(checkout, *args):
    """Return the output of a git config call made in the checkout, before the box is on ("" without git)."""
    try:
        done = loop_paths.run_in(checkout, ["config", "--global", "--includes", *args], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
        return ""
    return done.stdout if done.returncode == 0 else ""


def denied(path, home, secrets, words, names=()):
    """Say whether a resolved path is, holds or lies in a listed secret, or a part of it is one: a whole word
    (token, credential, secret and their plurals, a leading dot ignored) or a known secret file name. Parts are
    judged below the home folder only: the home folder's own name never counts."""
    if any(inside(path, secret) or inside(secret, path) for secret in secrets):
        return True
    below = os.path.relpath(path, home) if inside(path, home) and path != home else path
    return any(part.lower() in names or part.lower().lstrip(".") in words for part in below.split(os.sep))


def git_files(checkout, home, secrets, words, names=()):
    """Return (granted, denied): the paths git reads at its global level, found before the box is on.

    The global config files (an include, XDG_CONFIG_HOME and a preset GIT_CONFIG_GLOBAL too), the files an include
    or includeIf names (whether its condition holds here or not), the global ignore and attributes files (named or at
    their default place) and the hooks folder, each resolved. Granted read-only; one denied() refuses stays unreadable
    and git stops on it as on any unreadable file.
    """
    named = [item[5:] for item in git_output(checkout, "--show-origin", "-z", "--list").split("\0")
             if item.startswith("file:")]
    for entry in git_output(checkout, "--path", "--get-regexp", r"^include(if\..*)?\.path$").splitlines():
        value = entry.split(" ", 1)[1] if " " in entry else ""
        named.append(value if os.path.isabs(value) else os.path.join(home, value))
    for key in ("core.excludesFile", "core.attributesFile", "core.hooksPath"):
        value = git_output(checkout, "--path", "--get", key).strip()
        if value and os.path.isabs(value):
            named.append(value)
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    named += [os.path.join(config, "git", name) for name in ("config", "ignore", "attributes")]
    granted, refused = [], []
    for path in dict.fromkeys(os.path.realpath(path) for path in named if path):
        if os.path.exists(path):
            (refused if denied(path, home, secrets, words, names) else granted).append(path)
    return granted, refused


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


def shown(path, home):
    """Return a path as the line shows it: ~/ for the home folder."""
    return "~/" + os.path.relpath(path, home) if inside(path, home) and path != home else path


def not_stopped(namespace, version, filtered, unix=False, git=("~/.gitconfig",), refused=()):
    """Return what the box does not stop, for its network form, Landlock ABI, whether the socket filter is on,
    whether unix sockets were allowed (--allow-unix-sockets) and the git files it lets the command read."""
    open_unix = unix or not filtered
    kept = f"; left unreadable as secrets: {', '.join(refused)}" if refused else ""
    found = [f"reading git's config files, read-only: {', '.join(git) or 'none here'} (credential stores stay "
             f"hidden{kept})",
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


def line(namespace, version, filtered, unix=False, git=("~/.gitconfig",), refused=(), tmp=True, shm=True):
    """Return the one line the box prints when it is on."""
    if namespace:
        form = "private network, loopback works"
    elif filtered:
        form = "every IP socket refused, loopback (127.0.0.1) included"
    else:
        form = "Landlock's TCP rule, loopback (127.0.0.1) TCP included"
    sockets = ("; new unix sockets and datagram socketpairs refused, --allow-unix-sockets allows them"
               if filtered and not unix else "")
    missing = "; ".join(not_stopped(namespace, version, filtered, unix, git, refused))
    temp = "" if tmp else "; no private /tmp here: writes to /tmp itself are refused, TMPDIR names the box's folder"
    temp += "" if shm else "; no private /dev/shm here: the command reads and writes the real, shared one"
    return f"{PREFIX}on ({form}{sockets}{temp}; Landlock ABI {version}); not stopped: {missing}"


def private_temp(folder, java):
    """Point TMPDIR (and TMP, TEMP where set) at the box's own temp folder, and the JVM, which ignores them, if java."""
    os.environ["TMPDIR"] = folder
    for name in ("TMP", "TEMP"):
        if name in os.environ:
            os.environ[name] = folder
    if java:
        options = os.environ.get("JAVA_TOOL_OPTIONS", "")
        os.environ["JAVA_TOOL_OPTIONS"] = f"{options} -Djava.io.tmpdir={folder}".lstrip()


def enter(checkout, policy=None, unix=False):
    """Put this process in the box; return the lines to print.

    Network: a private namespace whose loopback is up; where that is refused, every IP socket is refused (seccomp)
    and Landlock's TCP rule holds too. Files and signals: Landlock. When the box is not available nothing changes and
    one line says so. New unix sockets are refused unless unix is true (socketpair always works); sockets inherited
    above stderr are closed. The command's temp folder is a new private one made in the system's, removed when the
    command ends (TMPDIR points at it) and shown at /tmp in a mount namespace of its own, so that a hard-coded /tmp
    works and the real one is out of reach; where that cannot be done (no namespaces, or the checkout, the cwd or a
    granted folder is under /tmp) the JVM's java.io.tmpdir points at it instead and /tmp itself is not granted.
    Raises Unsafe when the checkout or the temp
    folder overlaps a listed secret, or the temp folder lies in a hidden folder of the home folder.
    """
    _, reason = available()
    if reason:
        return [f"{PREFIX}not available ({reason}); the command ran without it"]
    home, version = os.path.realpath(os.path.expanduser("~")), abi()
    policy = load_policy() if policy is None else policy
    secrets = [os.path.realpath(os.path.join(home, path)) for path in policy["secrets"]]
    real = os.path.realpath(checkout)
    git, refused = git_files(real, home, secrets, policy["secret_words"], policy["secret_names"])
    parent = os.path.realpath(tempfile.gettempdir())
    check_places(real, parent, home, secrets)  # before anything is made in it
    private = os.path.realpath(tempfile.mkdtemp(prefix="verify-box-", dir=parent))
    clean_up_after(private)  # whatever happens next, the folder goes when this process ends
    policy_grants = [os.path.realpath(os.path.join(home, entry["path"]))
                     for key in ("home_read", "home_write") for entry in policy[key]]
    on_path, notes = path_folders(home, secrets, os.environ.get("PATH", ""), policy["secret_words"],
                                  policy["secret_names"], policy_grants)
    rules = grants(real, policy, home, version, git, private, on_path)
    reason = refusal(rules, home)
    if reason:
        return [f"{PREFIX}not available ({reason}); the command ran without it"]
    close_inherited_sockets()
    namespace = private_network_works()
    if namespace:
        enter_private_network()
    system, shared = os.path.realpath("/tmp"), os.path.realpath("/dev/shm")
    needed = [path for path, _ in rules if path != private] + [os.path.realpath(os.getcwd())]
    # a folder is shown over only if nothing the command needs is under it (it would vanish)
    want_tmp = os.path.isdir(system) and not any(inside(path, system) for path in needed)
    want_shm = os.path.isdir(shared) and not any(inside(path, shared) for path in needed + [private])
    mounted = shm = False
    if namespace or ((want_tmp or want_shm) and private_tmp_works(system if want_tmp else shared)):
        try:
            if not namespace:
                enter_mount_namespace()
            if want_tmp:
                bind_over(private, system)
                mounted = True
            if want_shm:
                mount_tmpfs(shared)
                shm = True
        except OSError:
            pass
    folder = system if mounted and parent == system else private  # the path the command can still reach it at
    rules = [(folder if path == private else path, rights) for path, rights in rules]
    private_temp(folder, java=not mounted)
    restrict(rules, version, stop_tcp=not namespace)
    try:
        filter_sockets(FAMILIES[namespace] + ((AF_UNIX,) if unix else ()), any_pair=unix)
        filtered = True
    except OSError:
        filtered = False
    return [line(namespace, version, filtered, unix, [shown(path, home) for path in git],
                 [shown(path, home) for path in refused], mounted, shm)] + notes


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
    for name in ("SIGPIPE", "SIGXFSZ"):  # Python ignores both and exec keeps that: a pipe closed early would not end it
        if hasattr(signal, name):  # not on Windows
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    try:
        os.execvp(words[0], words)
    except OSError as error:
        print(f"error: {words[0]} could not start: {error.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
