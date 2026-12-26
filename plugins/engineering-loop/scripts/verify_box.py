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

A pyvenv.cfg beside any PATH folder or its parent is read-only too, alone (python looks there for a venv, under any
TMPDIR): a plain small file with one name, no link, owned by this user or root, that reads as `key = value` lines
with a `home` key, no listed secret; nothing else around it. It is pinned to its inode when the rule is made.
"""
import argparse
import errno
import os
import signal
import subprocess
import sys
import tempfile

import suite_clone
from loop_md import console_replace
from verify_box_env import checkout_refusal, scrub, status
from verify_box_ns import (  # noqa: F401
    CLONE_NEWUSER, CLONE_NEWNET, CLONE_NEWNS, MS_NOSUID, MS_NODEV, MS_BIND, MS_REC, MS_PRIVATE, SIOCGIFFLAGS,
    SIOCSIFFLAGS, IFF_UP, close_inherited_sockets, map_ids, unshare, enter_private_network, mount, bind_over,
    mount_tmpfs, enter_mount_namespace, in_child, private_tmp_works, private_network_works, clean_up_after,
    private_temp
)
from verify_box_scan import (  # noqa: F401
    POLICY, PREFIX, Unsafe, load_policy, inside, check_places, SCAN_DEPTH, SCAN_ENTRIES, SECRET_LIKE, SECRET_PARTS,
    KEY_SUFFIXES, SCRIPT_START, starts_like_program, is_program, secret_like, holds_secret, path_folders, grants,
    git_output, denied, git_files, shown
)
from verify_box_cfg import venv_configs
from verify_box_sys import (  # noqa: F401
    CREATE_RULESET, ADD_RULE, RESTRICT_SELF, VERSION_FLAG, PATH_BENEATH, EXECUTE, WRITE_FILE, READ_FILE, READ_DIR,
    REFER, TRUNCATE, IOCTL_DEV, READ, FILE_ONLY, BIND_TCP, CONNECT_TCP, SCOPE_ABSTRACT_UNIX, SCOPE_SIGNAL,
    PR_SET_NO_NEW_PRIVS, PR_SET_SECCOMP, SECCOMP_MODE_FILTER, ARCHES, SYS_SOCKET, SYS_SOCKETPAIR, PAIR_TYPES,
    IO_URING_SETUP, X32_BIT, AF_UNIX, AF_INET, AF_NETLINK, AF_INET6, FAMILIES, PathBeneath, libc, call, abi,
    handled, restrict, SockFilter, SockFprog, assemble, seccomp_program, filter_sockets
)

NEEDED_ABI = 4  # Landlock's TCP rule came with ABI 4; a box that cannot stop TCP is no box (D2)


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


def refusal(rules, home):
    """Return why the box cannot keep the home folder out (a granted folder holds it), or ""."""
    for folder, _ in rules:
        if inside(home, folder):
            return f"the home folder {home} is inside {folder}, which the box grants, so the box cannot keep it out"
    return ""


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
    folder overlaps a listed secret, the temp folder lies in a hidden folder of the home folder, or the home folder
    is inside a folder the box grants (the box could not keep it out).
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
    configs = venv_configs(home, secrets, os.environ.get("PATH", ""), policy["secret_words"], policy["secret_names"])
    rules = grants(real, policy, home, version, git, private, on_path, configs)
    reason = refusal(rules, home)
    if reason:  # the box could run here but cannot keep the home folder out: no command runs in its place
        raise Unsafe(f"{reason}; run it again with HOME set to a folder outside that one")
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
    restrict(rules, version, stop_tcp=not namespace, pinned=configs)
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
    parser.add_argument("--keep", action="append", default=[], metavar="NAME",
                        help="a key the settings file's `Tests keep` line names, left in the command's environment")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    words = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not words:
        parser.error("name the command to run")
    if not os.path.isdir(args.checkout):
        parser.error(f"{args.checkout} is not a folder")
    wide = checkout_refusal(args.checkout)
    if wide:
        print(f"error: cannot check: the verify box will not start: {wide}", file=sys.stderr)
        return 2
    try:
        policy = load_policy()  # before the box: it cannot read this folder afterwards
        lines = enter(args.checkout, policy, unix=args.allow_unix_sockets)
    except Unsafe as error:
        print(f"error: cannot check: the verify box will not start: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"error: cannot check: the verify box could not be set up: {error}", file=sys.stderr)
        return 2
    if lines and lines[0].startswith(f"{PREFIX}on ("):  # a missing box keeps today's behaviour: nothing is removed
        removed = scrub(os.environ, policy, [name for name in args.keep if suite_clone.keepable(name)])
        if removed:
            lines[0] += f"; {status(removed)}"
    for line in lines:
        print(line, file=sys.stderr)
    sys.stderr.flush()
    for name in ("SIGPIPE", "SIGXFSZ"):  # Python ignores both and exec keeps that: a pipe closed early would not end it
        if hasattr(signal, name):  # not on Windows
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    try:
        if os.name == "nt":  # execvp there starts a new process and ends this one at once: no exit status, no quoting
            return subprocess.run(words, check=False).returncode
        os.execvp(words[0], words)
    except OSError as error:
        print(f"error: {words[0]} could not start: {error.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
