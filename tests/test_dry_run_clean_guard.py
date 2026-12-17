"""dry_run.py clean removes only a sandbox that start recorded, never a folder that merely holds the marker."""
import json
import os
import tempfile
import unittest

from helpers import mark_reported, run_script, write
from test_dry_run import Sandbox

MARKER = ".engineering-loop-dry-run"


class CleanGuard(Sandbox):
    """A real sandbox beside hand-made folders."""

    def setUp(self):
        """Start a dry run."""
        self.begin()
        self.record_file = os.path.join(self.person["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json")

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
            code, _, err = run_script("dry_run.py", "clean", folder, env=self.person)
            self.assertEqual(code, 2, err)
            self.assertIn("left alone", err)
            self.assertTrue(os.path.exists(os.path.join(folder, "precious.txt")))

    def test_a_copy_of_a_real_marker_in_another_folder_is_left_alone(self):
        with open(os.path.join(self.sandbox, MARKER), encoding="utf-8") as handle:
            copied = handle.read()
        folder = self.folder_with(copied)
        code, _, err = run_script("dry_run.py", "clean", folder, env=self.person)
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
        for name in ("origin.git", "production", "specs"):  # what start builds: so only the home check can refuse it
            os.makedirs(os.path.join(documents, name))
        self.forged(documents)
        env = {**self.person, "HOME": os.path.realpath(fake_home.name), "USERPROFILE": os.path.realpath(fake_home.name)}
        code, _, err = run_script("dry_run.py", "clean", documents, cwd=tempfile.gettempdir(), env=env)
        self.assertEqual(code, 2, err)
        self.assertIn("a direct child of your home", err)
        self.assertNotIn("lacks", err)
        self.assertTrue(os.path.exists(os.path.join(documents, "precious.txt")))

    def test_a_forged_record_and_marker_cannot_delete_a_folder_start_did_not_build(self):
        folder = self.folder_with(json.dumps({"token": "x"}))
        self.forged(folder)
        code, _, err = run_script("dry_run.py", "clean", folder, cwd=tempfile.gettempdir(), env=self.person)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.exists(os.path.join(folder, "precious.txt")))

    def test_a_sandbox_that_is_a_git_repository_root_is_left_alone(self):
        self.git(self.sandbox, "init", "-q")
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_the_current_folder_inside_the_sandbox_is_left_alone(self):
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, cwd=self.production, env=self.person)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_an_unreadable_record_is_refused(self):
        write(os.path.dirname(self.record_file), "dry-run-sandboxes.json", "{")
        code, _, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.sandbox))

    def test_a_real_sandbox_is_removed_and_forgotten(self):
        with open(self.record_file, encoding="utf-8") as handle:
            self.assertIn(self.sandbox, json.load(handle))
        mark_reported(os.path.dirname(self.record_file), self.sandbox)  # a run that never reported is kept
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, cwd=tempfile.gettempdir(), env=self.person)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))
        with open(self.record_file, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {})

    def test_a_folder_that_carries_its_own_marker_and_loop_home_record_cannot_vouch_for_itself(self):
        folder = self.folder_with(json.dumps({"token": "abc"}))
        for name in ("origin.git", "production", "specs", "loop-home"):
            os.makedirs(os.path.join(folder, name))
        write(os.path.join(folder, "loop-home"), "dry-run-sandboxes.json",
              json.dumps({folder: {"token": "abc", "parent": os.path.dirname(folder)}}))
        code, _, err = run_script("dry_run.py", "clean", folder, cwd=tempfile.gettempdir(), env=self.person)
        self.assertEqual(code, 2, err)
        self.assertIn("no matching record", err)
        self.assertTrue(os.path.exists(os.path.join(folder, "precious.txt")))

    def test_a_loop_home_inside_a_sandbox_cannot_vouch_for_a_folder_outside_it(self):
        victim = self.folder_with(json.dumps({"token": "t"}))
        for name in ("origin.git", "production", "specs"):
            os.makedirs(os.path.join(victim, name))
        inner = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json")  # a session can write it
        with open(inner, encoding="utf-8") as handle:
            found = json.load(handle)
        found[victim] = {"token": "t", "parent": os.path.dirname(victim)}
        write(os.path.dirname(inner), "dry-run-sandboxes.json", json.dumps(found))
        code, _, err = run_script("dry_run.py", "clean", victim, cwd=tempfile.gettempdir(), env=self.env)
        self.assertEqual(code, 2, err)
        self.assertIn("is in a dry-run sandbox", err)
        self.assertTrue(os.path.exists(os.path.join(victim, "precious.txt")))
        self.assertTrue(os.path.isdir(self.sandbox))

    def outside_victim(self):
        """Return (a folder with a forged marker and the folders start builds, an outside loop home that holds a forged
        record for it): all an item session can write, in places no sandbox holds."""
        victim = self.folder_with(json.dumps({"token": "t"}))
        for name in ("origin.git", "production", "specs"):
            os.makedirs(os.path.join(victim, name))
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(home.name, "dry-run-sandboxes.json",
              json.dumps({victim: {"token": "t", "parent": os.path.dirname(victim)}}))
        return victim, os.path.realpath(home.name)

    def test_clean_is_refused_in_a_loop_item_session_even_with_a_forged_record_in_an_outside_home(self):
        victim, home = self.outside_victim()
        env = {**self.person, "ENGINEERING_LOOP_HOME": home, "ENGINEERING_LOOP_ITEM_SESSION": "1"}
        code, _, err = run_script("dry_run.py", "clean", victim, cwd=tempfile.gettempdir(), env=env)
        self.assertEqual(code, 2, err)
        self.assertIn("loop item session", err)
        self.assertTrue(os.path.exists(os.path.join(victim, "precious.txt")))

    def test_clean_is_refused_from_a_folder_inside_a_sandbox_even_with_a_forged_record_in_an_outside_home(self):
        victim, home = self.outside_victim()
        env = {**self.person, "ENGINEERING_LOOP_HOME": home}
        code, _, err = run_script("dry_run.py", "clean", victim, cwd=self.production, env=env)
        self.assertEqual(code, 2, err)
        self.assertIn("inside a dry-run sandbox", err)
        self.assertTrue(os.path.exists(os.path.join(victim, "precious.txt")))

    def test_a_record_file_that_is_a_link_is_refused(self):
        victim = self.folder_with(json.dumps({"token": "t"}))
        for name in ("origin.git", "production", "specs"):
            os.makedirs(os.path.join(victim, name))
        elsewhere = write(os.path.dirname(victim), "forged.json",
                          json.dumps({victim: {"token": "t", "parent": os.path.dirname(victim)}}))
        os.remove(self.record_file)
        os.symlink(elsewhere, self.record_file)
        code, _, err = run_script("dry_run.py", "clean", victim, cwd=tempfile.gettempdir(), env=self.person)
        self.assertEqual(code, 2, err)
        self.assertIn("is a link", err)
        self.assertTrue(os.path.exists(os.path.join(victim, "precious.txt")))

    def test_start_refuses_a_folder_directly_under_home_and_creates_nothing(self):
        fake_home = tempfile.TemporaryDirectory()
        self.addCleanup(fake_home.cleanup)
        home = os.path.realpath(fake_home.name)
        env = {**self.person, "HOME": home, "USERPROFILE": home}
        target = os.path.join(home, "sbh")
        code, _, err = run_script("dry_run.py", "start", "--dir", target, cwd=tempfile.gettempdir(), env=env)
        self.assertEqual(code, 2, err)
        self.assertIn("direct child of your home", err)
        self.assertFalse(os.path.exists(target))
        self.assertEqual(os.listdir(home), [])

    def test_a_sandbox_in_the_temp_folder_is_cleaned_when_home_is_under_the_temp_folder(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        base = os.path.realpath(holder.name)
        home = os.path.join(base, "home")
        os.makedirs(home)
        env = {**self.person, "HOME": home, "USERPROFILE": home, "ENGINEERING_LOOP_HOME": os.path.join(home, "loop")}
        target = os.path.join(base, "sandbox")
        code, out, err = run_script("dry_run.py", "start", "--dir", target, cwd=base, env=env)
        self.assertEqual(code, 0, out + err)
        mark_reported(env["ENGINEERING_LOOP_HOME"], target)  # a run that never reported is kept
        code, out, err = run_script("dry_run.py", "clean", target, cwd=base, env=env)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(target))

    def test_a_refusal_names_the_place_that_fired_and_only_that_one(self):
        fake_home = tempfile.TemporaryDirectory()
        self.addCleanup(fake_home.cleanup)
        home = os.path.realpath(fake_home.name)
        env = {**self.person, "HOME": home, "USERPROFILE": home}
        code, _, err = run_script("dry_run.py", "start", "--dir", os.path.join(home, "sbh"), cwd=home, env=env)
        self.assertEqual(code, 2, err)
        self.assertIn("a direct child of your home", err)
        self.assertNotIn("git repository", err)
        self.assertNotIn("holds your home", err)

    def test_start_still_works_in_a_new_folder_and_clean_removes_it(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        target = os.path.join(os.path.realpath(holder.name), "a", "sb")
        code, out, err = run_script("dry_run.py", "start", "--dir", target, cwd=tempfile.gettempdir(), env=self.person)
        self.assertEqual(code, 0, out + err)
        mark_reported(self.person["ENGINEERING_LOOP_HOME"], target)  # a run that never reported is kept
        code, out, err = run_script("dry_run.py", "clean", target, cwd=tempfile.gettempdir(), env=self.person)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(target))


if __name__ == "__main__":
    unittest.main()
