"""The inside of the attack box: more walls, then the verify box, then the one command. Run by attack_box.py only.

Argv: report-descriptor scratch-folder mark -- command. "on" is written to the report only when every wall stands;
anything else there is why the command did not run.
"""
import ctypes
import json
import os
import resource
import signal
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I keeps the copy off the path; this is ours

import attack_box_walls  # noqa: E402
import verify_box  # noqa: E402
import verify_box_ns  # noqa: E402
from verify_box_scan import inside, load_policy  # noqa: E402
from verify_box_sys import READ, WRITE_FILE, READ_FILE, abi, call, handled, libc, restrict  # noqa: E402

CLONE_NEWNS, CLONE_NEWUSER, CLONE_NEWIPC, CLONE_NEWPID = 0x20000, 0x10000000, 0x08000000, 0x20000000
MOUNT_SETATTR, AT_FDCWD, AT_RECURSIVE, ATTR_RDONLY = 442, -100, 0x8000, 1
PR_SET_PDEATHSIG = 1
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom")


class MountAttr(ctypes.Structure):
    """struct mount_attr."""
    _fields_ = [(name, ctypes.c_uint64) for name in ("attr_set", "attr_clr", "propagation", "userns_fd")]


def set_mount(path, on, off, flags):
    """Set or clear mount flags on path (mount_setattr)."""
    attr = MountAttr(on, off, 0, 0)
    call(MOUNT_SETATTR, ctypes.c_int(AT_FDCWD), path.encode(), ctypes.c_uint(flags), ctypes.byref(attr),
         ctypes.c_size_t(ctypes.sizeof(attr)))


def read_only_but(folder):
    """Make every mount read-only except folder, in this mount namespace."""
    verify_box_ns.mount(None, "/", None, verify_box_ns.MS_REC | verify_box_ns.MS_PRIVATE)
    verify_box_ns.mount(folder, folder, None, verify_box_ns.MS_BIND)
    set_mount("/", ATTR_RDONLY, 0, AT_RECURSIVE)
    set_mount(folder, 0, ATTR_RDONLY, 0)


def cap_processes(limit):
    """Hold the number of processes and threads: per namespace where the kernel can, else per user."""
    release = os.uname().release.split(".")
    if (int(release[0]), int(release[1].split("-")[0])) >= (6, 14):  # earlier, this file is the whole machine's
        with open("/proc/sys/kernel/pid_max", "w", encoding="ascii") as handle:
            handle.write(str(limit))
    elif os.getuid() == 0:
        raise OSError("no way to hold an endless fork as root on this kernel")
    else:
        resource.setrlimit(resource.RLIMIT_NPROC, (limit, limit))


def box_policy(home):
    """Return the verify box's policy with its caches read-only and the git files out."""
    policy = load_policy()
    reads = [entry for entry in policy["home_read"] + policy["home_write"] if "git" not in entry["path"]
             and not entry["path"].startswith(".gradle")]
    return dict(policy, home_read=reads, home_write=[])


def narrow(scratch, policy, home):
    """A second Landlock layer: the verify box grants all of /dev and git's config files; this does not."""
    everything = handled(abi())
    rules = [(entry["path"], READ) for entry in policy["system_read"]]
    rules += [(os.path.join(home, entry["path"]), READ) for entry in policy["home_read"]]
    for folder in os.environ["PATH"].split(os.pathsep):
        folder = os.path.realpath(folder)
        if inside(folder, home) and folder != home:
            rules.append((folder, READ))
        root = os.path.dirname(folder)
        if os.path.isfile(os.path.join(root, "pyvenv.cfg")):
            rules.append((root, READ))
    rules += [(path, WRITE_FILE | READ_FILE) for path in DEVICES]
    rules += [(scratch, everything), ("/dev/shm", everything)]
    restrict([(path, rights) for path, rights in rules if os.path.exists(path)], abi(), stop_tcp=False)


def first_process(report, scratch, mark, command, limits):
    """The namespace's first process: build the walls, run the command, leave with its status."""
    libc().prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
    home = os.path.realpath(os.path.expanduser("~"))
    copy = os.path.join(scratch, "copy")
    cap_processes(limits["processes"])
    attack_box_walls.size_scratch(scratch, limits["scratch_bytes"])
    attack_box_walls.size_shared_memory(verify_box, limits["shm_bytes"])
    read_only_but(scratch)
    verify_box_ns.mount("proc", "/proc", "proc", verify_box_ns.MS_NOSUID | verify_box_ns.MS_NODEV)
    os.chdir(copy)
    policy = box_policy(home)
    lines = verify_box.enter(scratch, policy)
    on = lines[0] if lines else ""
    if "private network" not in on or "new unix sockets" not in on or "no private /dev/shm" in on:
        raise OSError(f"the network and sockets cannot all be closed: {on}")
    libc().prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)  # the new namespaces cleared it
    narrow(scratch, policy, home)
    os.chdir(copy)
    for kind, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, limits["file_bytes"]),
                        (resource.RLIMIT_CPU, limits["seconds"]), (resource.RLIMIT_DATA, limits["memory_bytes"])):
        resource.setrlimit(kind, (value, value))
    attack_box_walls.refuse_calls()  # last: the walls above needed some of these calls
    home_in = os.path.join(scratch, "home")
    env = {"PATH": os.environ["PATH"], "HOME": home_in, "TMPDIR": os.environ["TMPDIR"], "LANG": "C.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1", "GOCACHE": os.path.join(home_in, "go-build"), "GOTOOLCHAIN": "local",
           "GOPROXY": "off","GOMODCACHE": os.path.join(home, "go", "pkg", "mod"),
           "CI": "1", "ATTACK_MARK": mark}
    os.write(report, b"on\n")
    os.close(report)
    child = subprocess.Popen(command, env=env)
    while True:
        pid, status = os.wait()
        if pid == child.pid:
            return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)


def main(argv):
    """Enter the outer namespaces and run first_process as process 1 of a new one."""
    report, scratch, mark, command = int(argv[0]), os.path.realpath(argv[1]), argv[2], argv[4:]
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "attack_round.json"), encoding="utf-8") as file:
        limits = json.load(file)["limits"]
    kept = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
    os.environ.clear()  # no token or key of the person's reaches the command
    os.environ.update(kept, TMPDIR=os.path.join(scratch, "tmp"))
    try:
        verify_box_ns.close_inherited_sockets()
        verify_box_ns.unshare(CLONE_NEWUSER | CLONE_NEWNS | CLONE_NEWPID | CLONE_NEWIPC)
        child = os.fork()
    except OSError as error:
        os.write(report, f"namespaces are refused here: {error}".encode())
        return 3
    if child == 0:
        try:
            code = first_process(report, scratch, mark, command, limits)
        except BaseException as error:  # whatever stops a wall going up stops the command
            try:
                os.write(report, f"the box could not be set up: {error}".encode())
            except OSError:
                print(f"attack box: {error}", file=sys.stderr)
            code = 3
        sys.stdout.flush()
        os._exit(code)
    _, status = os.waitpid(child, 0)
    return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
