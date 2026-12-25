"""A run that is over stops its own check and nothing else; a reused process id is left alone."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)

sys.path.insert(0, SCRIPTS)
import lean_check  # noqa: E402
import lean_check_stop  # noqa: E402
import lean_kept  # noqa: E402
import lean_show  # noqa: E402
import loop_paths  # noqa: E402
from project_trust import start_time  # noqa: E402

# a stand-in check: holds the run's lock, records itself and starts a test run of its own, in a session of its own
CHECK = """import json, os, subprocess, sys, time
sys.path.insert(0, sys.argv[3])
import lean_check
from project_trust import start_time
run = sys.argv[1] + "/run"
lock = lean_check.try_lock(run + "/check.alive")
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
with open(run + "/child", "w") as handle:
    handle.write(str(child.pid))
with open(run + "/check.json", "w") as handle:
    json.dump({"pid": os.getpid(), "start": start_time(os.getpid())}, handle)
open(run + "/check.ready", "w").close()
time.sleep(60)
"""


def alive(pid):
    """Say whether a process runs: a zombie does not."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        if os.path.isdir("/proc/self"):
            return False
    return subprocess.run(["ps", "-p", str(pid)], capture_output=True, check=False).returncode == 0


@unittest.skipIf(os.name == "nt", "the stand-in's process group is POSIX; Windows ends the tree with taskkill /T")
class Stop(unittest.TestCase):
    """One stand-in check at work."""

    def setUp(self):
        root = tempfile.mkdtemp(prefix="lean-stop-")
        self.addCleanup(loop_paths.rmtree, root, ignore_errors=True)
        os.makedirs(os.path.join(root, "run"))
        write(root, "lean_check.py", CHECK)
        self.ctx = SimpleNamespace(repo=root, run=os.path.join(root, "run"), spec=root)
        self.check = subprocess.Popen([sys.executable, os.path.join(root, "lean_check.py"), root, "key", SCRIPTS])
        self.addCleanup(self.end)
        until = time.monotonic() + 30
        while not os.path.exists(os.path.join(self.ctx.run, "check.ready")):
            self.assertLess(time.monotonic(), until, "the stand-in never began")
            time.sleep(0.05)
        with open(os.path.join(self.ctx.run, "child"), encoding="utf-8") as handle:
            self.child = int(handle.read())

    def end(self):
        """End what is left of the stand-in."""
        for pid in (getattr(self, "child", 0), self.check.pid):
            if pid and alive(pid):
                os.kill(pid, 9)
        self.check.wait()

    def record(self, **changed):
        """Change what the job file says."""
        held = lean_check.job(self.ctx)
        with open(os.path.join(self.ctx.run, "check.json"), "w", encoding="utf-8") as handle:
            json.dump({**held, **changed}, handle)

    def stopped(self):
        """Say whether the check and its test run are both gone."""
        self.check.wait(timeout=10)
        until = time.monotonic() + 10
        while alive(self.child) and time.monotonic() < until:
            time.sleep(0.05)
        return not alive(self.child)

    def test_a_run_that_is_over_stops_its_check_and_its_tests(self):
        with mock.patch.object(lean_kept, "forget"):
            self.assertEqual(lean_show.told(self.ctx, "over \n"), "over")
        self.assertTrue(self.stopped())

    def test_a_reused_process_id_is_not_touched(self):
        for changed in ({"start": "1"}, {"start": None}, {"pid": os.getpid(), "start": start_time(os.getpid())}):
            with self.subTest(changed=changed):
                held = lean_check.job(self.ctx)
                self.record(**changed)
                self.assertFalse(lean_check_stop.stop(self.ctx))
                self.assertTrue(alive(self.check.pid) and alive(self.child))
                self.record(**held)

    def test_a_check_of_another_project_is_not_touched(self):
        other = tempfile.mkdtemp(prefix="lean-stop-other-")
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        self.assertFalse(lean_check_stop.stop(SimpleNamespace(**{**vars(self.ctx), "repo": other})))
        self.assertTrue(alive(self.check.pid))


if __name__ == "__main__":
    unittest.main()
