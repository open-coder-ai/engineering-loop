"""verify_checkout.py's record of checkouts: parallel prepares keep every entry, a damaged record is never emptied,
and a path on another drive is outside, not an error."""
import json
import ntpath
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import verify_checkout  # noqa: E402

SCRIPT = os.path.join(SCRIPTS, "verify_checkout.py")


class Registry(RepoCase):
    """Real repositories, real processes."""

    def setUp(self):
        """A repository, a loop home and a parent folder for the checkouts."""
        super().setUp()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.home = os.path.join(os.path.realpath(holder.name), "home")
        self.parent = os.path.join(os.path.realpath(holder.name), "checkouts")
        os.makedirs(self.parent)
        self.env = {**os.environ, "ENGINEERING_LOOP_HOME": self.home}

    def record(self):
        """Return the checkouts the record lists."""
        with open(os.path.join(self.home, "verify-checkouts.json"), encoding="utf-8") as handle:
            return json.load(handle)["checkouts"]

    def test_sixteen_parallel_prepares_are_all_recorded(self):
        commands = [[sys.executable, SCRIPT, "prepare", "--repo", self.repo, "--into", self.parent]
                    for _ in range(16)]
        running = [subprocess.Popen(command, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True) for command in commands]
        results = [process.communicate() + (process.returncode,) for process in running]
        self.assertEqual([code for _, _, code in results], [0] * 16, [err for _, err, _ in results])
        made = {os.path.realpath(os.path.join(self.parent, name)) for name in os.listdir(self.parent)}
        self.assertEqual(len(made), 16)
        self.assertEqual(set(self.record()), made)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".reserve.lock")))

    def test_a_truncated_record_is_refused_not_replaced_and_leaves_no_checkout(self):
        os.makedirs(self.home)
        path = os.path.join(self.home, "verify-checkouts.json")
        write(self.home, "verify-checkouts.json", '{"checkouts": {"/a": {"tok')
        result = subprocess.run([sys.executable, SCRIPT, "prepare", "--repo", self.repo, "--into", self.parent],
                                env=self.env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("refusing to replace", result.stderr)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"checkouts": {"/a": {"tok')
        self.assertEqual(os.listdir(self.parent), [])

    def test_publishing_the_record_is_an_atomic_replace(self):
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            with mock.patch.object(verify_checkout.loop_paths, "replace_record", wraps=verify_checkout.loop_paths.replace_record) as atomic:
                verify_checkout.write_record({"/x": {"token": "t", "repo": "/r"}})
        self.assertEqual(atomic.call_count, 1)
        self.assertEqual(os.listdir(self.home), ["verify-checkouts.json"])


class Drives(unittest.TestCase):
    """The module's os.path is ntpath: C: and D: paths on a Linux runner."""

    def test_a_path_on_another_drive_is_not_inside(self):
        with mock.patch.object(verify_checkout.os, "path", ntpath):
            self.assertFalse(verify_checkout.inside("C:\\work\\a", "D:\\repo"))
            self.assertFalse(verify_checkout.inside("D:\\repo", "C:\\work\\a"))
            self.assertTrue(verify_checkout.inside("D:\\repo\\sub", "d:\\repo"))

    def test_prepare_on_another_drive_gets_past_the_inside_check(self):
        answers = {"rev-parse": "a" * 40}

        def fake_git(_folder, *args):
            """Answer rev-parse with a commit, or the repository's top on drive D:."""
            return "D:\\repo" if "--show-toplevel" in args else answers["rev-parse"]
        with mock.patch.object(verify_checkout.os, "path", ntpath), \
                mock.patch.object(ntpath, "isdir", return_value=True), \
                mock.patch.object(verify_checkout, "run_git", fake_git), \
                mock.patch.object(verify_checkout.tempfile, "mkdtemp", side_effect=OSError(13, "denied")):
            with self.assertRaises(SystemExit) as stopped:
                verify_checkout.prepare("D:\\repo", "HEAD", "C:\\work")
        self.assertEqual(stopped.exception.code, 2)

    def test_clean_on_another_drive_reaches_the_removal(self):
        real = "C:\\work\\engineering-loop-verify-abcd1234"
        entry = {"token": "t", "repo": "D:\\repo"}
        removed = []
        with mock.patch.object(verify_checkout.os, "path", ntpath), \
                mock.patch.object(ntpath, "islink", return_value=False), \
                mock.patch.object(verify_checkout.loop_paths, "exclusive"), \
                mock.patch.object(verify_checkout, "read_record", return_value={ntpath.realpath(real): entry}), \
                mock.patch.object(verify_checkout, "write_record"), \
                mock.patch.object(verify_checkout, "recorded_commit", return_value=("", "t")), \
                mock.patch.object(verify_checkout.loop_paths, "rmtree", side_effect=removed.append), \
                mock.patch.object(verify_checkout.loop_paths, "home", return_value="D:\\home"), \
                mock.patch.object(ntpath, "expanduser", return_value="D:\\users\\me"), \
                mock.patch.object(verify_checkout.os, "getcwd", return_value="D:\\repo"):
            self.assertEqual(verify_checkout.clean(real), 0)
        self.assertEqual(removed, [ntpath.realpath(real)])


if __name__ == "__main__":
    unittest.main()
