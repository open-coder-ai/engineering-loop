"""The A1 harness's replay copies a fixture home that the gate writes to while the copy runs.

The gate's mark_hook_seen writes hook-seen.json in the fixture home through a temporary file and os.replace. With
several harness workers, one worker's copy could list that temporary file and another worker's gate call rename it
away before the copy reached it: shutil.copytree then raised "No such file or directory".
"""
import concurrent.futures
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_differential"))
sys.path.insert(0, SCRIPTS)
import diff_replay  # noqa: E402
import loop_gate  # noqa: E402


def fixture(root):
    """Make the smallest fixture prepare() copies: a prod folder and a home with hook-seen.json."""
    os.makedirs(os.path.join(root, "prod"))
    os.makedirs(os.path.join(root, "home"))
    with open(os.path.join(root, "prod", "README.md"), "w", encoding="utf-8") as handle:
        handle.write("x\n")
    loop_gate.write_json_atomically(os.path.join(root, "home", "hook-seen.json"), {"repos": {}})
    return {"root": root, "prod": os.path.join(root, "prod")}


class PrepareRace(unittest.TestCase):
    """prepare() copies the fixture home even while a gate call is writing hook-seen.json in it."""

    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work, True)
        self.fx = fixture(os.path.join(self.work, "fx"))
        self.home = os.path.join(self.fx["root"], "home")

    def test_temporary_file_renamed_away_during_the_copy(self):
        """Deterministic: the temp file is listed, then renamed onto hook-seen.json before it is copied."""
        temporary = os.path.join(self.home, "hook-seen.json.abc123.tmp")
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write('{"repos": {}}\n')
        real_scandir = os.scandir

        def scandir_then_rename(path):
            entries = list(real_scandir(path))
            if os.path.realpath(path) == os.path.realpath(self.home) and os.path.exists(temporary):
                os.replace(temporary, os.path.join(self.home, "hook-seen.json"))

            class Listing(list):
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

            return Listing(entries)

        scratch = os.path.join(self.work, "scratch")
        os.makedirs(scratch)
        with mock.patch.object(shutil.os, "scandir", scandir_then_rename):
            copy, home, _system = diff_replay.prepare(self.fx, scratch)
        self.assertTrue(os.path.isfile(os.path.join(home, "hook-seen.json")))
        self.assertTrue(os.path.isfile(os.path.join(copy, "README.md")))
        self.assertEqual([name for name in os.listdir(home) if name.endswith(".tmp")], [])

    def test_several_workers_while_the_gate_writes(self):
        """Six workers copy the fixture while the gate's own atomic write runs on hook-seen.json in a loop."""
        stop = threading.Event()

        def gate_writes():
            calls = 0
            while not stop.is_set():
                calls += 1
                loop_gate.write_json_atomically(os.path.join(self.home, "hook-seen.json"), {"calls": calls})

        def worker(index):
            for round_ in range(30):
                scratch = os.path.join(self.work, f"w{index}-{round_}")
                os.makedirs(scratch)
                diff_replay.prepare(self.fx, scratch)
                shutil.rmtree(scratch)

        writer = threading.Thread(target=gate_writes)
        writer.start()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                for future in [pool.submit(worker, index) for index in range(6)]:
                    future.result()
        finally:
            stop.set()
            writer.join()


if __name__ == "__main__":
    unittest.main()
