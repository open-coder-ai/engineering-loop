"""The attack box's own walls: the caller's environment, memory, disk, namespaces and keyrings."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS  # also sets the suite's own HOME and git config
from test_attack_box import why_no_box

sys.path.insert(0, SCRIPTS)
import attack_box  # noqa: E402
import attack_box_walls  # noqa: E402

NO_BOX = why_no_box()
FILTERED = sys.platform.startswith("linux")

PROBE = r'''
import ctypes, glob, json, os, platform, subprocess, sys, threading
found = {}
def attempt(name, work):
    try:
        found[name] = "GOT OUT: %r" % (work(),)
    except BaseException as error:
        found[name] = "stopped: %s %s" % (type(error).__name__, getattr(error, "errno", ""))
libc = ctypes.CDLL(None, use_errno=True)
def call(number, *args):
    if libc.syscall(ctypes.c_long(number), *args) < 0:
        raise OSError(ctypes.get_errno(), "refused")
def token():
    for path in glob.glob("/proc/[0-9]*/environ") + glob.glob("/proc/[0-9]*/cmdline"):
        try:
            with open(path, "rb") as handle:
                if b"a-made-token" in handle.read():
                    return path
        except OSError:
            pass
    raise LookupError("nowhere")
def fill(path, count):
    with open(path, "wb") as handle:
        for _ in range(count):
            handle.write(b"x" * (1 << 20))
def thread():
    one = threading.Thread(target=int)
    one.start()
    one.join()
    return subprocess.run([sys.executable, "-c", "pass"], check=True).returncode
NUMBERS = {"x86_64": (272, 56, 435, 308, 250), "aarch64": (97, 220, 435, 268, 219)}[platform.machine()]
UNSHARE, CLONE, CLONE3, SETNS, KEYCTL = NUMBERS
attempt("token_under_proc", token)
attempt("unshare_user", lambda: call(UNSHARE, 0x10000000))
attempt("unshare_time", lambda: call(UNSHARE, 0x80))
attempt("clone_user", lambda: call(CLONE, 0x10000000 | 17, 0, 0, 0, 0))
attempt("clone3", lambda: call(CLONE3, 0, 0))
attempt("setns", lambda: call(SETNS, 0, 0))
attempt("keyring", lambda: call(KEYCTL, 0, -3, 0))
attempt("hidden_memory", lambda: os.memfd_create("x"))
attempt("one_big_allocation", lambda: len(bytearray(3 << 30)))
attempt("fill_the_disk", lambda: [fill("big%d" % n, 200) for n in range(6)])
for n in range(6):
    if os.path.exists("big%d" % n):
        os.remove("big%d" % n)
attempt("fill_shared_memory", lambda: fill("/dev/shm/big", 100))
attempt("control_threads_and_processes", thread)
print("FOUND " + json.dumps(found))
'''


@unittest.skipIf(NO_BOX, f"the attack box cannot run here: {NO_BOX}")
class Walls(unittest.TestCase):
    """One probe runs in the box and tries each wall."""

    @classmethod
    def setUpClass(cls):
        """Run the probe once, with a made token in the caller's environment."""
        scratch = attack_box.new_scratch()
        cls.addClassCleanup(attack_box.drop, scratch)
        with open(os.path.join(scratch, "copy", "probe.py"), "w", encoding="utf-8") as handle:
            handle.write(PROBE)
        with mock.patch.dict(os.environ, {"MY_MADE_TOKEN": "a-made-token"}):
            _, cls.output = attack_box.run([sys.executable, "probe.py"], scratch)
        line = [line for line in cls.output.splitlines() if line.startswith("FOUND ")]
        cls.found = json.loads(line[0][6:]) if line else {}

    def says(self, **wanted):
        """Each attempt ended as wanted."""
        for name, expected in wanted.items():
            self.assertEqual(self.found.get(name, "not tried").strip(), expected, f"{name}\n{self.output[-2000:]}")

    def test_the_caller_s_environment_is_nowhere_under_proc(self):
        self.says(token_under_proc="stopped: LookupError")

    def test_no_new_namespace_and_no_keyring(self):
        refused = "stopped: PermissionError 1"
        self.says(unshare_user=refused, unshare_time=refused, clone_user=refused, clone3="stopped: OSError 38",
                  setns=refused, keyring=refused, hidden_memory=refused)

    def test_memory_and_disk_are_held(self):
        self.says(one_big_allocation="stopped: MemoryError", fill_the_disk="stopped: OSError 28",
                  fill_shared_memory="stopped: OSError 28")

    def test_threads_and_processes_still_start(self):
        self.says(control_threads_and_processes="GOT OUT: 0")


@unittest.skipIf(NO_BOX, f"the attack box cannot run here: {NO_BOX}")
class Total(unittest.TestCase):
    """The memory of all the processes together."""

    def test_many_processes_over_the_cap_are_stopped(self):
        code = ("import subprocess, sys, time\n"
                "for _ in range(4):\n"
                "    subprocess.Popen([sys.executable, '-c', 'import time; x = bytearray(b\"x\") * (100 << 20); "
                "time.sleep(60)'])\n"
                "time.sleep(60)")
        scratch = attack_box.new_scratch()
        self.addCleanup(attack_box.drop, scratch)
        with mock.patch.dict(attack_box.LIMITS, memory_bytes=200 << 20, seconds=60):
            status, output = attack_box.run([sys.executable, "-c", code], scratch)
        self.assertEqual(status, 124, output)
        self.assertIn("bytes of memory", output)


class Check(unittest.TestCase):
    """`check` says in one line which walls stand, or why nothing runs."""

    def said(self):
        """Return `check`'s exit code and output."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = attack_box.main(["check"])
        return code, out.getvalue()

    @unittest.skipIf(NO_BOX, "needs the box")
    def test_it_names_every_wall_in_one_line(self):
        code, said = self.said()
        self.assertEqual((code, said.count("\n")), (0, 1), said)
        for wall in ("network", "environment", "keyrings", "namespaces", "memory", "disk", "processes"):
            self.assertIn(wall, said)
        self.assertIn(attack_box.MEASURED, said)

    def test_a_wall_that_cannot_be_built_is_said_in_one_line_and_nothing_runs(self):
        with mock.patch.object(attack_box, "unavailable", return_value="no namespace filter written for riscv64"):
            code, said = self.said()
        self.assertEqual((code, said.count("\n")), (3, 1), said)
        self.assertIn("riscv64", said)


@unittest.skipUnless(FILTERED, "seccomp is Linux only")
class Filter(unittest.TestCase):
    """The filter's program."""

    def test_both_machines_have_one_and_another_has_none(self):
        for machine in ("x86_64", "aarch64"):
            self.assertGreater(len(attack_box_walls.refusals(machine)), 10)
        with self.assertRaises(OSError):
            attack_box_walls.refusals("riscv64")
