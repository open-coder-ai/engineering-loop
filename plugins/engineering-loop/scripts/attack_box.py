"""Run one test command on a throwaway copy of a project, in a closed box, or say why it cannot and do not run it.

The box is the verify box (verify_box.py) with more around it (attack_box_inner.py): its own process, user and IPC
namespaces, a read-only file tree but for the throwaway folder, a narrower Landlock layer, no network at all outside a
private loopback, a cap on processes and a time limit. Nothing here has an option or a variable that turns one of
these off; where one cannot be had, nothing is run.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import loop_paths
import verify_box
from loop_md import console_replace
from verify_box_scan import KEY_SUFFIXES, load_policy

HERE = os.path.dirname(os.path.abspath(__file__))
INNER = os.path.join(HERE, "attack_box_inner.py")
with open(os.path.join(HERE, "attack_round.json"), encoding="utf-8") as _handle:
    _DATA = json.load(_handle)
LIMITS, MEASURED = _DATA["limits"], _DATA["measured"]
NOT_RUN = "the attack box cannot run here"


class Refused(Exception):
    """The box or the copy will not be made: the reason is the message."""


def kernel_caps_forks(release=None):
    """Say whether this kernel keeps pid_max per process namespace (6.14 and later)."""
    parts = (release or os.uname().release).split(".")
    try:
        return (int(parts[0]), int(parts[1].split("-")[0])) >= (6, 14)
    except (ValueError, IndexError):
        return False


def unavailable():
    """Return why no attack test can be run on this system, or "" when the box can be tried."""
    if not sys.platform.startswith("linux"):
        return f"the network cannot be cut on {sys.platform}: the box needs Linux namespaces and Landlock"
    ready, reason = verify_box.available()
    if not ready:
        return reason
    if os.getuid() == 0 and not kernel_caps_forks():
        return "as root on a kernel before 6.14 an endless fork cannot be held"
    return ""


def git(folder, *args):
    """Return what git prints in folder; raise Refused when it fails."""
    done = loop_paths.run_in(folder, list(args), capture_output=True, text=True, encoding="utf-8",
                             errors="surrogateescape", timeout=120, check=False)
    if done.returncode:
        raise Refused(f"git {args[0]} failed in {folder}: {done.stderr.strip()[:300]}")
    return done.stdout


def project_top(folder):
    """Return the top of the person's repository that holds folder, refusing the home folder or one that holds it."""
    top = os.path.realpath(git(folder, "rev-parse", "--show-toplevel").strip())
    home = os.path.realpath(os.path.expanduser("~"))
    if top == os.path.realpath(os.sep) or os.path.commonpath([top, home]) == top:
        raise Refused(f"{top} is the home folder or holds it, which is not a project")
    return top


def secret_name(relative, policy):
    """Say whether a file is one the copy leaves out: a key, a credential file or a .env."""
    name = os.path.basename(relative).lower()
    names = {item.lower() for item in policy["secret_names"]}
    return name in names or name == ".env" or name.startswith(".env.") or name.endswith(KEY_SUFFIXES)


def listed(top):
    """Return the project's files: tracked and new ones git does not ignore, plus the listed dependency folders."""
    found = [name for name in git(top, "ls-files", "-co", "--exclude-standard", "-z").split("\0") if name]
    for folder in LIMITS["dependency_folders"]:
        for root, dirs, files in os.walk(os.path.join(top, folder)):
            links = [name for name in dirs if os.path.islink(os.path.join(root, name))]
            found += [os.path.relpath(os.path.join(root, name), top) for name in files + links]
    return found


def left_out(relative):
    """Say whether a path holds the loop's own records, which say how the code was written."""
    return any(part in LIMITS["left_out_folders"] for part in relative.replace(os.sep, "/").split("/"))


def copy_project(top, destination):
    """Copy the project's files to destination, without its history, records, secrets or outward links."""
    policy = load_policy()
    base = os.path.realpath(destination)
    size = 0
    for relative in dict.fromkeys(listed(top)):
        source = os.path.join(top, relative)
        if left_out(relative) or secret_name(relative, policy) or not os.path.lexists(source):
            continue
        # a folder on the way may be a link that leads out of the project
        parent = os.path.realpath(os.path.dirname(source))
        if os.path.commonpath([parent, top]) != top:
            continue
        target = os.path.join(base, relative)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.islink(source):
            aim = os.path.realpath(source)
            if os.path.commonpath([aim, top]) == top and not secret_name(aim, policy):
                os.symlink(os.path.relpath(os.path.join(base, os.path.relpath(aim, top)),
                                           os.path.dirname(target)), target)
            continue
        if not os.path.isfile(source):
            continue
        size += os.path.getsize(source)
        if size > LIMITS["copy_bytes"]:
            raise Refused(f"the project is over {LIMITS['copy_bytes']} bytes, too large to copy")
        shutil.copy2(source, target)


def new_scratch():
    """Return a new private folder holding copy/, tmp/ and home/; the caller removes it with drop()."""
    scratch = os.path.realpath(tempfile.mkdtemp(prefix="attack-box-"))
    for name in ("copy", "tmp", "home"):
        os.mkdir(os.path.join(scratch, name))
    return scratch


def drop(scratch):
    """Remove a scratch folder made by new_scratch."""
    loop_paths.rmtree(scratch, ignore_errors=True)


def resident(root):
    """Return the bytes of memory the processes below root hold, a shared page counted once among them."""
    parents = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open(f"/proc/{name}/stat", "rb") as handle:
                    parents[int(name)] = int(handle.read().rsplit(b")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue  # it ended while being read
    below, found = {root}, True
    while found:
        found = {pid for pid, parent in parents.items() if parent in below and pid not in below}
        below |= found
    total = 0
    for pid in below - {root}:
        try:
            with open(f"/proc/{pid}/smaps_rollup", "rb") as handle:
                share = [line for line in handle if line.startswith(b"Pss:")]
            total += int(share[0].split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            continue
    return total


def watch(process):
    """Wait for the box; return why it has to be stopped, or "" when it ended by itself."""
    end = time.monotonic() + LIMITS["seconds"]
    while process.poll() is None:
        if time.monotonic() > end:
            return f"stopped after {LIMITS['seconds']} s"
        if resident(process.pid) > LIMITS["memory_bytes"]:
            return f"stopped: its processes held over {LIMITS['memory_bytes']} bytes of memory"
        time.sleep(0.05)
    return ""


def run(command, scratch, mark=""):
    """Run command in the box in scratch/copy; return (exit code, output).

    Raises Refused when the box is not there: the command has then not run.
    """
    reason = unavailable()
    if reason:
        raise Refused(f"{NOT_RUN}: {reason}")
    # the box's first process is readable from inside (/proc/1/environ): it is started with nothing of the person's
    clean = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as report:
        process = subprocess.Popen(
            [sys.executable, "-I", INNER, str(report.fileno()), scratch, mark, "--", *command],
            stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, pass_fds=(report.fileno(),),
            start_new_session=True, cwd=os.path.join(scratch, "copy"), env=clean)
        try:
            over = watch(process)
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)  # the namespace's first process goes, and all with it
            except ProcessLookupError:
                pass
            process.wait()
        report.seek(0)
        said = report.read().decode("utf-8", "replace")
        output.seek(0, os.SEEK_END)
        output.seek(max(0, output.tell() - LIMITS["output_bytes"]))
        text = output.read().decode("utf-8", "replace")
    if not said.startswith("on\n"):
        raise Refused(f"{NOT_RUN}: {said.strip() or text.strip()[-300:] or 'the box did not start'}")
    if over:
        return 124, f"{text}\nattack box: {over}"
    return process.returncode, text


def main(argv=None):
    """`check`: say whether attack tests can run here, by running an empty command in the box."""
    console_replace()
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["check"]:
        asked = argv in (["-h"], ["--help"])
        print("usage: attack_box.py check", file=sys.stdout if asked else sys.stderr)
        return 0 if asked else 2
    scratch = new_scratch()
    try:
        run([sys.executable, "-c", "pass"], scratch)
    except Refused as error:
        print(error)
        return 3
    finally:
        drop(scratch)
    print(f"the attack box runs here: no network, writes only in the copy, none of your environment or keyrings, no "
          f"new namespaces, {LIMITS['seconds']} s, {LIMITS['processes']} processes, "
          f"{LIMITS['memory_bytes'] >> 30} GiB of memory, {LIMITS['scratch_bytes'] >> 30} GiB of disk; {MEASURED}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
