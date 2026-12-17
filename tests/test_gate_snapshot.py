"""loop_gate.py check snapshot: the folder-mode stage-end check (SC-3g), and the limit of the "tests lock" label."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, person_only, run_script

sys.path.insert(0, SCRIPTS)


class Base(unittest.TestCase):
    """A plain folder in folder mode with its state folder and loop home."""

    def setUp(self):
        """Make the folder, choose folder mode for it, and name the paths a test needs."""
        self.tmp = tempfile.mkdtemp(prefix="el-gsnap-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.realpath(os.path.join(self.tmp, "work"))
        self.state = os.path.join(self.tmp, "state")
        self.specs_folder = os.path.join(self.tmp, "loop-specs")
        os.makedirs(self.specs_folder)
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "home")}
        os.makedirs(self.folder)
        self.put("a.txt", "a\n")
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--state", self.state,
                                    "--specs-folder", self.specs_folder,
                                    env=self.env)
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
            os.makedirs(self.state, exist_ok=True)
            for top, folders, names in os.walk(self.tmp):
                for one in [top] + [os.path.join(top, name) for name in folders + names]:
                    if not os.path.islink(one) and (os.path.isdir(one) or os.stat(one).st_mode & 0o777):
                        os.chmod(one, 0o777)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "folder_backend.py"), "--state", self.state,
                               *args], capture_output=True, text=True, check=False, preexec_fn=preexec)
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

    @person_only
    def test_a_clean_snapshot_with_its_anchor_is_ok(self):
        head = self.snapshot()
        code, out, err = self.check(head)
        self.assertEqual((code, err), (0, ""), out)

    @person_only
    def test_no_anchor_could_not_check(self):
        self.snapshot()
        code, _, err = self.check(None)
        self.assertEqual(code, 2)
        self.assertIn("cannot check", err)

    @person_only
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

    @person_only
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
        self.assertNotIn("pass: ", out)

    @person_only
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

    @person_only
    def test_an_altered_store_could_not_check(self):
        head = self.snapshot()
        log = os.path.join(self.state, "log.jsonl")
        with open(log, encoding="utf-8") as handle:
            entry = json.loads(handle.read())
        entry["files"] = 99
        with open(log, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n")
        self.assertEqual(self.check(head)[0], 2)


class Covered(Base):
    """`check snapshot` reads the snapshot the anchor covers, the one verify_folder reads (review of 19ad1b4)."""

    def locked_run(self):
        """Take snapshots 1 (taken in setUp's folder), 2 clean and 3 with an unreadable file; return the head hashes."""
        heads = [self.snapshot(), self.snapshot()]
        path = self.put("c.txt", "secret\n")
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        heads.append(self.snapshot(drop=True))
        return heads, path

    @person_only
    def test_an_anchor_before_the_unreadable_snapshot_does_not_see_it(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        heads, _ = self.locked_run()
        self.assertEqual(self.check(heads[1])[0], 0)

    @person_only
    def test_an_anchor_at_the_unreadable_snapshot_refuses_even_after_a_clean_one(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        heads, path = self.locked_run()
        self.assertEqual(self.check(heads[2])[0], 2)
        os.chmod(path, 0o644)
        self.snapshot()
        code, _, err = self.check(heads[2])
        self.assertEqual(code, 2, err)
        self.assertIn("c.txt", err)

    @person_only
    def test_the_newest_anchor_is_clean_once_the_file_is_readable(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        _, path = self.locked_run()
        os.chmod(path, 0o644)
        self.assertEqual(self.check(self.snapshot())[0], 0)

    @person_only
    def test_check_and_verify_folder_agree_on_the_entry(self):
        import verify_folder
        heads = [self.snapshot(), self.snapshot()]
        self.assertEqual(self.check(heads[0])[0], 0)
        with mock.patch.dict(os.environ, self.env):
            entries, number = verify_folder.covered(self.state, heads[0])
        self.assertEqual(number, 1)
        self.assertEqual(len(entries), 2)


class Swapped(Base):
    """A file swapped for a link or a special file drops out of the next snapshot; the check names it."""

    @person_only
    def test_a_regular_file_swapped_for_a_symlink_is_could_not_check(self):
        self.snapshot()
        os.remove(os.path.join(self.folder, "a.txt"))
        os.symlink("elsewhere", os.path.join(self.folder, "a.txt"))
        code, _, err = self.check(self.snapshot())
        self.assertEqual(code, 2)
        self.assertIn("a.txt", err)
        self.assertIn("take a new snapshot and verify against it", err)
        self.assertIn("put the regular file back", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    @person_only
    def test_a_regular_file_swapped_for_a_fifo_is_could_not_check(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no fifo here")
        self.snapshot()
        os.remove(os.path.join(self.folder, "a.txt"))
        os.mkfifo(os.path.join(self.folder, "a.txt"))
        code, _, err = self.check(self.snapshot())
        self.assertEqual(code, 2)
        self.assertIn("a.txt", err)

    @person_only
    def test_the_stage_end_check_of_the_verify_record_names_it_too(self):
        import verify_folder
        self.snapshot()
        os.remove(os.path.join(self.folder, "a.txt"))
        os.symlink("elsewhere", os.path.join(self.folder, "a.txt"))
        head = self.snapshot()
        with mock.patch.dict(os.environ, self.env), self.assertRaises(verify_folder.Cannot) as caught:
            verify_folder.findings(self.folder, self.folder, False, head)
        self.assertIn("a.txt", str(caught.exception))

    @person_only
    def test_a_link_that_was_never_a_regular_file_is_ok(self):
        os.symlink("elsewhere", os.path.join(self.folder, "link"))
        self.snapshot()
        self.assertEqual(self.check(self.snapshot())[0], 0)

    @person_only
    def test_a_deleted_file_is_ok(self):
        self.snapshot()
        os.remove(os.path.join(self.folder, "a.txt"))
        self.assertEqual(self.check(self.snapshot())[0], 0)

    @person_only
    def test_a_file_turned_into_a_folder_is_ok(self):
        self.snapshot()
        os.remove(os.path.join(self.folder, "a.txt"))
        self.put("a.txt/inner.txt", "x\n")
        self.assertEqual(self.check(self.snapshot())[0], 0)

    @person_only
    def test_the_ok_line_does_not_claim_links_were_read(self):
        out = self.check(self.snapshot())[1]
        self.assertNotIn("every file", out)
        self.assertIn("links and special files are not stored", out)

    @person_only
    def test_a_tests_lock_file_swapped_for_a_link_is_refused_by_verify_lock(self):
        spec = os.path.join(self.folder, "specs", "001-t")
        os.makedirs(spec)
        self.put("tests/test_a.py", "a = 1\n")
        code, _, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--folder", self.folder,
                                  "--also", "tests/test_a.py", env=self.env)
        self.assertEqual(code, 0, err)
        os.remove(os.path.join(self.folder, "tests", "test_a.py"))
        os.symlink("elsewhere", os.path.join(self.folder, "tests", "test_a.py"))
        head = self.snapshot()
        code, out, err = run_script("check_tests_locked.py", "verify-lock", spec, "--folder", self.folder, "--anchor",
                                    head, env=self.env)
        self.assertNotEqual(code, 0, (out, err))


class LabelLimit(Base):
    """A "tests lock" snapshot cannot be told from one taken by hand: the limit is in the setup notice."""

    @person_only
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
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--state", self.state,
                                    "--specs-folder", self.specs_folder,
                                    env=self.env)
        self.assertEqual(code, 0, err)
        self.assertIn("tests lock", out)
        self.assertIn("label", out)


if __name__ == "__main__":
    unittest.main()
