"""dry_run.py clean removes only a sandbox that start recorded, never a folder that merely holds the marker."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write
from test_dry_run import Sandbox

MARKER = ".engineering-loop-dry-run"


class CleanGuard(Sandbox):
    """A real sandbox beside hand-made folders."""

    def setUp(self):
        """Start a dry run."""
        self.begin()
        self.record_file = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json")

    def folder_with(self, marker_text):
        """Return a folder holding precious files and a marker file with the text."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        folder = os.path.join(os.path.realpath(holder.name), "mine")
        write(folder, "precious.txt", "keep\n")
        write(folder, MARKER, marker_text)
        return folder

    def test_a_folder_holding_only_the_marker_is_left_alone(self):
        for text in ("{}\n", json.dumps({"case": "word-count"}), json.dumps({"case": "x", "token": "guess"})):
            folder = self.folder_with(text)
            code, _, err = run_script("dry_run.py", "clean", folder, env=self.env)
            self.assertEqual(code, 2, err)
            self.assertIn("left alone", err)
            self.assertTrue(os.path.exists(os.path.join(folder, "precious.txt")))

    def test_a_copy_of_a_real_marker_in_another_folder_is_left_alone(self):
        with open(os.path.join(self.sandbox, MARKER), encoding="utf-8") as handle:
            copied = handle.read()
        folder = self.folder_with(copied)
        code, _, err = run_script("dry_run.py", "clean", folder, env=self.env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.exists(os.path.join(folder, "precious.txt")))

    def forged(self, folder, parent=None):
        """Write a record entry for a folder, as a session that can write the loop home could."""
        with open(self.record_file, encoding="utf-8") as handle:
            found = json.load(handle)
        found[folder] = {"token": "x", "parent": parent or os.path.dirname(folder)}
        write(os.path.dirname(self.record_file), "dry-run-sandboxes.json", json.dumps(found))

    def test_a_forged_record_and_marker_cannot_delete_a_folder_under_home(self):
        fake_home = tempfile.TemporaryDirectory()
        self.addCleanup(fake_home.cleanup)
        documents = os.path.join(os.path.realpath(fake_home.name), "Documents")
        write(documents, "precious.txt", "keep\n")
        write(documents, MARKER, json.dumps({"token": "x"}))
        self.forged(documents)
        env = {**self.env, "HOME": os.path.realpath(fake_home.name), "USERPROFILE": os.path.realpath(fake_home.name)}
        code, _, err = run_script("dry_run.py", "clean", documents, cwd=tempfile.gettempdir(), env=env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.exists(os.path.join(documents, "precious.txt")))

    def test_a_forged_record_and_marker_cannot_delete_a_folder_start_did_not_build(self):
        folder = self.folder_with(json.dumps({"token": "x"}))
        self.forged(folder)
        code, _, err = run_script("dry_run.py", "clean", folder, cwd=tempfile.gettempdir(), env=self.env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.exists(os.path.join(folder, "precious.txt")))

    def test_a_sandbox_that_is_a_git_repository_root_is_left_alone(self):
        self.git(self.sandbox, "init", "-q")
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_the_current_folder_inside_the_sandbox_is_left_alone(self):
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, cwd=self.production, env=self.env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_an_unreadable_record_is_refused(self):
        write(os.path.dirname(self.record_file), "dry-run-sandboxes.json", "{")
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.env)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_real_sandbox_is_removed_and_forgotten(self):
        with open(self.record_file, encoding="utf-8") as handle:
            self.assertIn(self.sandbox, json.load(handle))
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, cwd=tempfile.gettempdir(), env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))
        with open(self.record_file, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {})


if __name__ == "__main__":
    unittest.main()
