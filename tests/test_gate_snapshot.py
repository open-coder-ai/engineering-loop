"""loop_gate.py check snapshot: the folder-mode stage-end check (SC-3g), and the limit of the "tests lock" label."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script


class Base(unittest.TestCase):
    """A plain folder in folder mode with its state folder and loop home."""

    def setUp(self):
        """Make the folder, choose folder mode for it, and name the paths a test needs."""
        self.tmp = tempfile.mkdtemp(prefix="el-gsnap-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.realpath(os.path.join(self.tmp, "work"))
        self.state = os.path.join(self.tmp, "state")
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "home")}
        os.makedirs(self.folder)
        self.put("a.txt", "a\n")
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--state", self.state, env=self.env)
        self.assertEqual((code, err), (0, ""), out)

    def put(self, rel, text):
        """Write a text file under the folder and return its path."""
        path = os.path.join(self.folder, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as out:
            out.write(text)
        return path

    def backend(self, *args, drop=False):
        """Run folder_backend.py on the state folder; as `nobody` when asked and running as root."""
        preexec = None
        if drop and hasattr(os, "geteuid") and os.geteuid() == 0:
            def preexec():
                """Give up root in the child so mode 000 means something."""
                os.setgroups([])
                os.setgid(65534)
                os.setuid(65534)
            for path in (self.tmp, self.folder, self.state):
                os.makedirs(path, exist_ok=True)
                os.chmod(path, 0o777)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "folder_backend.py"), "--state", self.state, *args],
                              capture_output=True, text=True, check=False, preexec_fn=preexec)
        return done.returncode, done.stdout.strip(), done.stderr

    def snapshot(self, label="", drop=False):
        """Take a snapshot and return the head hash after it."""
        args = ["snapshot", self.folder] + (["--label", label] if label else [])
        code, _, err = self.backend(*args, drop=drop)
        self.assertEqual(code, 0, err)
        code, head, err = self.backend("head")
        self.assertEqual(code, 0, err)
        return head

    def check(self, anchor):
        """Run `loop_gate.py check snapshot` and return (exit code, stdout, stderr)."""
        args = ["check", "snapshot", "--folder", self.folder] + (["--anchor", anchor] if anchor else [])
        return run_script("loop_gate.py", *args, env=self.env)


class Check(Base):
    """What the stage-end check says."""

    def test_a_clean_snapshot_with_its_anchor_is_ok(self):
        head = self.snapshot()
        code, out, err = self.check(head)
        self.assertEqual((code, err), (0, ""), out)

    def test_no_anchor_could_not_check(self):
        self.snapshot()
        code, _, err = self.check(None)
        self.assertEqual(code, 2)
        self.assertIn("cannot check", err)

    def test_a_wrong_anchor_could_not_check(self):
        self.snapshot()
        self.assertEqual(self.check("0" * 64)[0], 2)

    def test_folder_mode_not_set_could_not_check(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        code, _, err = run_script("loop_gate.py", "check", "snapshot", "--folder", other, "--anchor", "0" * 64,
                                  env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("cannot check", err)

    def test_an_unreadable_file_is_could_not_check_never_clean(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        path = self.put("sub/locked.txt", "secret\n")
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        head = self.snapshot(drop=True)
        code, out, err = self.check(head)
        self.assertEqual(code, 2, out)
        self.assertIn("sub/locked.txt", err)
        self.assertNotIn("ok", out)

    def test_each_unreadable_file_is_named(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        for rel in ("one.txt", "two.txt"):
            path = self.put(rel, "x\n")
            os.chmod(path, 0)
            self.addCleanup(os.chmod, path, 0o644)
        _, _, err = self.check(self.snapshot(drop=True))
        self.assertIn("one.txt", err)
        self.assertIn("two.txt", err)

    def test_an_altered_store_could_not_check(self):
        head = self.snapshot()
        log = os.path.join(self.state, "log.jsonl")
        with open(log, encoding="utf-8") as handle:
            entry = json.loads(handle.read())
        entry["files"] = 99
        with open(log, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n")
        self.assertEqual(self.check(head)[0], 2)


class LabelLimit(Base):
    """A "tests lock" snapshot cannot be told from one taken by hand: the limit is in the setup notice."""

    def test_a_hand_labelled_snapshot_has_the_keys_of_the_one_lock_takes(self):
        self.put("specs/001-t/x.txt", "x\n")
        self.put("tests/test_a.py", "a = 1\n")
        self.snapshot("tests lock")
        code, _, err = run_script("check_tests_locked.py", "lock", os.path.join(self.folder, "specs", "001-t"),
                                  "--task", "T01", "--folder", self.folder, "--also", "tests/test_a.py", env=self.env)
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.state, "log.jsonl"), encoding="utf-8") as handle:
            entries = [json.loads(line) for line in handle.read().splitlines()]
        labelled = [entry for entry in entries if entry["label"] == "tests lock"]
        self.assertEqual(len(labelled), 2)
        self.assertEqual(set(labelled[0]), set(labelled[1]))

    def test_the_setup_notice_states_the_limit(self):
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--state", self.state, env=self.env)
        self.assertEqual(code, 0, err)
        self.assertIn("tests lock", out)
        self.assertIn("label", out)


if __name__ == "__main__":
    unittest.main()
