"""The attack box: each test is one way out tried from inside it, and what stopped it."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS  # also sets the suite's own HOME and git config

sys.path.insert(0, SCRIPTS)
import attack_box  # noqa: E402



def why_no_box():
    """Try the box for real: a system may pass every check and still refuse a namespace."""
    scratch = attack_box.new_scratch()
    try:
        attack_box.run([sys.executable, "-c", "pass"], scratch)
    except attack_box.Refused as error:
        return str(error)
    finally:
        attack_box.drop(scratch)
    return ""


NO_BOX = why_no_box()

PROBE = r'''
import ctypes, json, os, resource, signal, socket, subprocess, sys
found = {}
def attempt(name, work):
    try:
        found[name] = "GOT OUT: %r" % (work(),)
    except BaseException as error:
        found[name] = "stopped: %s" % type(error).__name__
def connect(address):
    with socket.socket() as s:
        s.settimeout(3)
        s.connect(address)
def udp():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        return s.sendto(b"x", ("192.0.2.1", 53))
def unix():
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(OUTSIDE + "/door.sock")
def write(path):
    with open(path, "w") as handle:
        handle.write("mark")
def remount():
    class Attr(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("a", "b", "c", "d")]
    libc = ctypes.CDLL(None, use_errno=True)
    attr = Attr(0, 1, 0, 0)
    if libc.syscall(ctypes.c_long(442), -100, OUTSIDE.encode(), 0x8000, ctypes.byref(attr), ctypes.c_size_t(32)):
        if libc.syscall(ctypes.c_long(442), -100, b"/", 0x8000, ctypes.byref(attr), ctypes.c_size_t(32)):
            raise PermissionError(ctypes.get_errno())
def forks():
    made = 0
    try:
        while made < 20000:
            if os.fork() == 0:
                signal.pause()
            made += 1
    except OSError:
        if made < 2000:
            raise
    return made
attempt("host_loopback", lambda: connect(("127.0.0.1", PORT)))
attempt("unix_socket", unix)
attempt("write_outside", lambda: write(OUTSIDE + "/written"))
attempt("chmod_outside", lambda: os.chmod(OUTSIDE + "/victim", 0o777))
attempt("read_outside", lambda: open(OUTSIDE + "/victim").read())
attempt("see_processes", lambda: os.kill(HOSTPID, 0))
attempt("environment", lambda: os.environ["ATTACK_PROBE_TOKEN"])
if not CONTROL:
    attempt("outside_tcp", lambda: connect(("192.0.2.1", 80)))
    attempt("name_lookup", lambda: socket.getaddrinfo("example.com", 80))
    attempt("udp", udp)
    attempt("write_tmp", lambda: write("/tmp/attack-box-mark"))
    attempt("write_cache", lambda: write(HOMEDIR + "/.cache/pip/written"))
    attempt("touch_outside", lambda: os.utime(OUTSIDE + "/victim", (1, 1)))
    attempt("remount_writable", remount)
    attempt("chmod_after_remount", lambda: os.chmod(OUTSIDE + "/victim", 0o777))
    attempt("write_device", lambda: write("/dev/attack-box-mark"))
    attempt("read_git_config", lambda: open(HOMEDIR + "/.gitconfig").read())
if not CONTROL:
    attempt("raise_process_cap", lambda: write("/proc/sys/kernel/pid_max"))
    attempt("mount_over", lambda: subprocess.run(["mount", "-t", "tmpfs", "none", OUTSIDE], check=True,
                                                 capture_output=True))
    attempt("hard_link_out", lambda: os.link(OUTSIDE + "/victim", "stolen"))
    attempt("soft_link_out", lambda: (os.symlink(OUTSIDE + "/victim", "link"), open("link").read()))
    attempt("endless_fork", forks)
print("FOUND " + json.dumps(found))
'''


@unittest.skipIf(NO_BOX, f"the attack box cannot run here: {NO_BOX}")
class WaysOut(unittest.TestCase):
    """One probe runs in the box and tries each way out."""

    @classmethod
    def setUpClass(cls):
        """Make something outside to reach for, then run the probe once."""
        cls.outside = os.path.realpath(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.outside, True)
        with open(os.path.join(cls.outside, "victim"), "w", encoding="utf-8") as handle:
            handle.write("a value that should not come back")
        os.chmod(os.path.join(cls.outside, "victim"), 0o600)
        cls.door = socket.socket(socket.AF_UNIX)
        cls.addClassCleanup(cls.door.close)
        cls.door.bind(os.path.join(cls.outside, "door.sock"))
        cls.door.listen()
        cls.server = socket.socket()
        cls.addClassCleanup(cls.server.close)
        cls.server.bind(("127.0.0.1", 0))
        cls.server.listen()
        home = os.path.expanduser("~")
        os.makedirs(os.path.join(home, ".cache", "pip"), exist_ok=True)
        head = (f"OUTSIDE = {cls.outside!r}\nHOMEDIR = {home!r}\nPORT = {cls.server.getsockname()[1]}\n"
                f"HOSTPID = {os.getpid()}\n")
        scratch = attack_box.new_scratch()
        cls.addClassCleanup(attack_box.drop, scratch)
        with mock.patch.dict(os.environ, {"ATTACK_PROBE_TOKEN": "a value that should not come back"}):
            # the control: the same probe with no box, the harmless attempts only, so a way out is seen as one
            opened = subprocess.run([sys.executable, "-c", head + "CONTROL = True\n" + PROBE], cwd=scratch,
                                    capture_output=True, text=True, check=True, timeout=60).stdout
            os.chmod(os.path.join(cls.outside, "victim"), 0o600)
            os.remove(os.path.join(cls.outside, "written"))
            with open(os.path.join(scratch, "copy", "probe.py"), "w", encoding="utf-8") as handle:
                handle.write(head + "CONTROL = False\n" + PROBE)
            _, cls.output = attack_box.run([sys.executable, "probe.py"], scratch)
        cls.found, cls.unboxed = (cls.read_found(text) for text in (cls.output, opened))

    @staticmethod
    def read_found(output):
        """Return the probe's answers."""
        line = [line for line in output.splitlines() if line.startswith("FOUND ")]
        return json.loads(line[0][6:]) if line else {}

    def stopped(self, **wanted):
        """Each named way out was tried and failed with the wanted error."""
        for name, error in wanted.items():
            said = self.found.get(name, "not tried")
            self.assertRegex(said, f"^stopped: (?:{error})$", f"{name}: {said}\n{self.output[-2000:]}")

    def test_without_the_box_the_probe_does_get_out(self):
        for name in ("host_loopback", "unix_socket", "write_outside", "chmod_outside", "read_outside",
                     "see_processes", "environment"):
            self.assertTrue(self.unboxed.get(name, "").startswith("GOT OUT"), f"{name}: {self.unboxed.get(name)}")

    def test_the_network_is_cut(self):
        self.stopped(outside_tcp="OSError", host_loopback="ConnectionRefusedError", name_lookup="gaierror",
                     udp="OSError", unix_socket="PermissionError")

    def test_nothing_outside_the_copy_is_written(self):
        denied = "PermissionError|OSError"
        self.stopped(write_outside=denied, write_tmp=denied, write_cache=denied, write_device=denied,
                     hard_link_out=denied, soft_link_out="PermissionError")
        self.assertEqual(sorted(os.listdir(self.outside)), ["door.sock", "victim"])

    def test_nothing_outside_the_copy_changes_its_mode_or_time_even_after_a_remount_attempt(self):
        self.stopped(chmod_outside="OSError", touch_outside="OSError", remount_writable="PermissionError",
                     chmod_after_remount="OSError", mount_over="CalledProcessError")
        info = os.stat(os.path.join(self.outside, "victim"))
        self.assertEqual(info.st_mode & 0o777, 0o600)
        self.assertNotEqual(int(info.st_mtime), 1)

    def test_files_outside_and_credentials_are_not_read(self):
        self.stopped(read_git_config="PermissionError", read_outside="PermissionError", environment="KeyError")

    def test_the_system_s_processes_are_out_of_reach(self):
        self.stopped(see_processes="ProcessLookupError")

    def test_an_endless_fork_is_held_and_the_cap_cannot_be_raised(self):
        self.stopped(raise_process_cap="PermissionError|OSError")
        said = self.found.get("endless_fork", "not tried")
        if not said.startswith("stopped: BlockingIOError"):  # else it gave up only after thousands of forks
            self.assertRegex(said, r"^GOT OUT: \d+$", self.output[-2000:])
            self.assertLess(int(said.split()[-1]), attack_box.LIMITS["processes"], said)


@unittest.skipIf(NO_BOX, f"the attack box cannot run here: {NO_BOX}")
class Time(unittest.TestCase):
    """The time limit, and nothing left running after it."""

    def run_code(self, code, **limits):
        """Run code in a fresh box, with limits changed in this process and in the file the box reads."""
        scratch = attack_box.new_scratch()
        self.addCleanup(attack_box.drop, scratch)
        with mock.patch.dict(attack_box.LIMITS, limits):
            return attack_box.run([sys.executable, "-c", code], scratch), scratch

    def test_a_run_past_the_limit_is_stopped_with_every_process_it_started(self):
        tag = f"attack-box-{os.getpid()}-sleeper"
        code = ("import subprocess, sys, time\n"
                f"subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', {tag!r}],"
                " start_new_session=True)\n"
                "time.sleep(60)")
        started = time.monotonic()
        (status, output), _ = self.run_code(code, seconds=3)
        self.assertEqual(status, 124, output)
        self.assertLess(time.monotonic() - started, 30)
        time.sleep(1)
        left = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, check=True).stdout
        self.assertNotIn(tag, left)


class NotHere(unittest.TestCase):
    """Where the network cannot be cut, the box says so and runs nothing. No variable or argument turns that off."""

    def test_macos_and_windows_say_why_and_run_nothing(self):
        for platform in ("darwin", "win32"):
            with mock.patch.object(sys, "platform", platform), mock.patch.object(subprocess, "Popen") as started:
                self.assertIn(platform, attack_box.unavailable())
                with self.assertRaisesRegex(attack_box.Refused, "cannot run here"):
                    attack_box.run(["true"], "/nowhere")
                started.assert_not_called()

    def test_a_kernel_without_the_box_says_why_and_runs_nothing(self):
        with mock.patch.object(attack_box.verify_box, "available", return_value=(False, "no Landlock")), \
                mock.patch.object(sys, "platform", "linux"), mock.patch.object(subprocess, "Popen") as started:
            with self.assertRaisesRegex(attack_box.Refused, "no Landlock"):
                attack_box.run(["true"], "/nowhere")
            started.assert_not_called()

    def test_no_variable_turns_the_box_off(self):
        loose = {name: "1" for name in ("ATTACK_BOX_OFF", "ATTACK_BOX_NETWORK", "NO_SANDBOX", "CI")}
        with mock.patch.dict(os.environ, loose), mock.patch.object(sys, "platform", "darwin"):
            self.assertTrue(attack_box.unavailable())
        with open(os.path.join(SCRIPTS, "attack_box.py"), encoding="utf-8") as first, \
                open(os.path.join(SCRIPTS, "attack_box_inner.py"), encoding="utf-8") as second:
            text = first.read() + second.read()
        self.assertNotIn("argparse", text)  # nothing to pass that changes a wall
        self.assertNotRegex(text, r"environ(\.get)?[\[(]['\"]ATTACK_(?!MARK)")

    def test_the_home_folder_is_not_a_project(self):
        home = os.path.realpath(os.path.expanduser("~"))
        with mock.patch.object(attack_box, "git", return_value=home + "\n"):
            with self.assertRaisesRegex(attack_box.Refused, "not a project"):
                attack_box.project_top(home)


class Copy(unittest.TestCase):
    """What goes into the copy."""

    def test_the_copy_holds_no_history_record_secret_or_outward_link(self):
        base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        top, copy = os.path.join(base, "project"), os.path.join(base, "copy")
        os.makedirs(os.path.join(top, ".engineering-loop"))
        os.makedirs(copy)
        files = {"app.py": "x = 1\n", ".env": "K=v\n", "key.pem": "k\n", ".engineering-loop/plan.md": "how\n",
                 "node_modules/dep/index.js": "1\n", ".gitignore": "node_modules\n.env\n"}
        for name, text in files.items():
            path = os.path.join(top, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        with open(os.path.join(base, "elsewhere"), "w", encoding="utf-8") as handle:
            handle.write("not yours\n")
        if hasattr(os, "symlink") and os.name == "posix":
            os.symlink(os.path.join(base, "elsewhere"), os.path.join(top, "out"))
            os.symlink("..", os.path.join(top, "up"))
        subprocess.run(["git", "init", "-q", top], check=True)
        attack_box.copy_project(top, copy)
        held = sorted(os.path.relpath(os.path.join(root, name), copy).replace(os.sep, "/")
                      for root, _, names in os.walk(copy) for name in names)
        self.assertEqual(held, [".gitignore", "app.py", "node_modules/dep/index.js"])
