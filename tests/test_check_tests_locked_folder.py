"""check_tests_locked.py in folder mode: the tests lock by sha256 in a plain folder, its history from the chained log."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import RepoCase, SCRIPTS, person_only, run_script, write
from seal_helpers import approve_change

LOCKED = "check_tests_locked.py"


class Base(unittest.TestCase):
    """A plain project folder holding two test files and a spec folder, a loop home and a state folder."""

    def setUp(self):
        """Make the folder, choose folder mode for it, and name the paths a test needs."""
        self.tmp = tempfile.mkdtemp(prefix="el-flock-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.realpath(os.path.join(self.tmp, "work"))
        self.state = os.path.join(self.tmp, "state")
        self.specs_folder = os.path.join(self.tmp, "loop-specs")
        os.makedirs(self.specs_folder)
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "home")}
        self.spec = os.path.join(self.folder, "specs", "001-thing")
        os.makedirs(self.spec)
        self.put("tests/test_a.py", "a = 1\n")
        self.put("tests/test_b.py", "b = 2\n")
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--state", self.state,
                                    "--specs-folder", self.specs_folder,
                                    env=self.env)
        self.assertEqual((code, err), (0, ""), out)

    def put(self, rel, text):
        """Write a text file under the folder and return its path."""
        path = os.path.join(self.folder, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as out:
            out.write(text)
        return path

    def tool(self, *args, env=None):
        """Run check_tests_locked.py with the temporary loop home."""
        return run_script(LOCKED, *args, env={**self.env, **(env or {})})

    def lock(self, *extra, files=("tests/test_a.py", "tests/test_b.py")):
        """Lock the test files for task T01 in folder mode and return (exit code, stdout, stderr)."""
        return self.tool("lock", self.spec, "--task", "T01", "--folder", self.folder, "--also", *files, *extra)

    def locked(self):
        """Lock both test files; assert it worked."""
        code, out, err = self.lock()
        self.assertEqual((code, err), (0, ""), out)

    def snap(self):
        """Take a snapshot and return the head hash a person would keep."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder)
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = run_script("folder_backend.py", "--state", self.state, "head")
        self.assertEqual((code, err), (0, ""))
        return out.strip()

    def head(self):
        """Return the head hash of the snapshot log as it is now."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "head")
        self.assertEqual((code, err), (0, ""))
        return out.strip()

    def hand_edit_hash(self, name, text):
        """Change a test file and rewrite its hash in the lock by hand, as a writer who wants it unlocked would."""
        import hashlib
        self.put(name, text)
        new = hashlib.sha256(text.encode()).hexdigest()
        self.edit_lock(lambda data: data["tasks"]["T01"]["files"].update({name: new}))

    def verify(self, anchor, *extra, env=None):
        """Run verify-lock in folder mode with an anchor (or none)."""
        args = ["verify-lock", self.spec, "--folder", self.folder, *extra]
        return self.tool(*args, *(["--anchor", anchor] if anchor else []), env=env)

    def refused(self, result, *words):
        """Assert one stderr line, exit 2, the words in it, and no traceback."""
        code, out, err = result
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith("error: "), err)
        self.assertNotIn("Traceback", err)
        for word in words:
            self.assertIn(word, err)

    def lock_file(self):
        """Return the path of the spec folder's tests lock."""
        return os.path.join(self.spec, "tests-lock.json")

    def edit_lock(self, change):
        """Rewrite the lock by hand with a function that edits its parsed content."""
        with open(self.lock_file(), encoding="utf-8") as source:
            data = json.load(source)
        change(data)
        with open(self.lock_file(), "w", encoding="utf-8") as out:
            json.dump(data, out, indent=2, sort_keys=True)
            out.write("\n")


class Lock(Base):
    """lock and verify-lock on raw sha256 of the folder's files."""

    def test_lock_writes_a_lock_of_the_files_sha256(self):
        self.locked()
        with open(self.lock_file(), encoding="utf-8") as source:
            files = json.load(source)["tasks"]["T01"]["files"]
        import hashlib
        self.assertEqual(files["tests/test_a.py"], hashlib.sha256(b"a = 1\n").hexdigest())
        self.assertEqual(set(files), {"tests/test_a.py", "tests/test_b.py"})

    @person_only
    def test_unchanged_files_verify_clean(self):
        self.locked()
        code, out, err = self.verify(self.snap())
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("2 locked file(s) unchanged", out)

    @person_only
    def test_an_edited_test_file_is_changed(self):
        self.locked()
        anchor = self.snap()
        self.put("tests/test_a.py", "a = 2\n")
        code, out, _ = self.verify(anchor)
        self.assertEqual(code, 1, out)
        self.assertIn("CHANGED (1 of 2", out)
        self.assertIn("- tests/test_a.py", out)

    @person_only
    def test_a_deleted_test_file_is_changed(self):
        self.locked()
        anchor = self.snap()
        os.remove(os.path.join(self.folder, "tests", "test_b.py"))
        code, out, _ = self.verify(anchor)
        self.assertEqual(code, 1, out)
        self.assertIn("- tests/test_b.py is no longer a regular file", out)

    @person_only
    def test_a_test_file_swapped_for_a_link_is_changed(self):
        if os.name == "nt":
            self.skipTest("links need privileges on Windows")
        self.locked()
        anchor = self.snap()
        path = os.path.join(self.folder, "tests", "test_a.py")
        os.remove(path)
        os.symlink(os.path.join(self.folder, "tests", "test_b.py"), path)
        code, out, _ = self.verify(anchor)
        self.assertEqual(code, 1, out)
        self.assertIn("- tests/test_a.py is no longer a regular file", out)

    def test_a_locked_file_with_other_content_needs_an_approval(self):
        self.locked()
        self.put("tests/test_a.py", "a = 2\n")
        code, out, _ = self.lock()
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertIn("tests/test_a.py", out)

    @person_only
    def test_an_approved_change_is_clean_once_snapshotted(self):
        self.locked()
        self.snap()
        self.put("tests/test_a.py", "a = 2\n")
        approve_change(self, self.spec, self.folder, ["tests/test_a.py"], env=self.env, folder=True)
        code, out, err = self.lock("--reason", "fixture moved", "--approved-by", "reviewer-agent")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("1 changed with approval", out)
        code, out, err = self.verify(self.snap())
        self.assertEqual((code, err), (0, ""), out)

    def test_a_directory_symlink_in_the_path_cannot_be_locked(self):
        if os.name == "nt":
            self.skipTest("links need privileges on Windows")
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "x.py"), "w", encoding="utf-8") as out:
            out.write("x\n")
        os.symlink(outside, os.path.join(self.folder, "via"))
        code, out, err = self.lock(files=("via/x.py",))
        self.assertEqual(code, 2, (out, err))
        self.assertIn("not a regular file", err)


class History(Base):
    """The lock's history is the lock as each snapshot of the chained log held it."""

    @person_only
    def test_a_hash_rewritten_by_hand_is_caught(self):
        self.locked()
        anchor = self.snap()
        self.put("tests/test_a.py", "a = 2\n")
        import hashlib
        new = hashlib.sha256(b"a = 2\n").hexdigest()
        self.edit_lock(lambda data: data["tasks"]["T01"]["files"].update({"tests/test_a.py": new}))
        code, out, _ = self.verify(anchor)
        self.assertEqual(code, 1, out)
        self.assertIn("THE LOCK WAS CHANGED BY HAND", out)
        self.assertIn("tests/test_a.py has had another hash in the lock", out)

    @person_only
    def test_an_entry_dropped_by_hand_is_caught(self):
        self.locked()
        anchor = self.snap()
        self.edit_lock(lambda data: data["tasks"]["T01"]["files"].pop("tests/test_b.py"))
        code, out, _ = self.verify(anchor)
        self.assertEqual(code, 1, out)
        self.assertIn("T01 no longer locks tests/test_b.py", out)

    @person_only
    def test_a_deleted_lock_is_caught_and_named_as_a_snapshot_fact(self):
        self.locked()
        anchor = self.snap()
        os.remove(self.lock_file())
        code, out, _ = self.verify(anchor)
        self.assertEqual(code, 1, out)
        self.assertIn("was in an earlier snapshot and is gone", out)
        self.assertNotIn("specs repo", out)

    @person_only
    def test_a_hand_edit_that_a_later_snapshot_recorded_is_still_caught(self):
        self.locked()
        self.snap()
        self.edit_lock(lambda data: data["tasks"]["T01"]["files"].pop("tests/test_b.py"))
        code, out, _ = self.verify(self.snap())
        self.assertEqual(code, 1, out)
        self.assertIn("T01 no longer locks tests/test_b.py", out)

    @person_only
    def test_a_snapshotted_lock_that_cannot_be_read_is_not_clean(self):
        self.locked()
        with open(self.lock_file(), "rb") as source:
            kept = source.read()
        with open(self.lock_file(), "w", encoding="utf-8") as out:
            out.write("not json\n")
        self.snap()
        with open(self.lock_file(), "wb") as out:
            out.write(kept)
        code, out, _ = self.verify(self.snap())
        self.assertEqual(code, 1, out)
        self.assertIn("cannot be read", out)

    def test_lock_takes_the_snapshot_that_starts_the_history(self):
        code, out, err = self.lock()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("snapshot 1:", out)
        self.assertIn("anchor", out)
        with open(os.path.join(self.state, "log.jsonl"), encoding="utf-8") as source:
            self.assertEqual(json.loads(source.readline())["label"], "tests lock")

    def test_the_first_lock_verifies_against_its_own_snapshot(self):
        self.locked()
        code, out, err = self.verify(self.head())
        self.assertEqual((code, err), (0, ""), out)

    @person_only
    def test_a_hash_rewritten_before_any_other_snapshot_is_caught(self):
        self.locked()
        self.hand_edit_hash("tests/test_a.py", "a = 2\n")
        code, out, _ = self.verify(self.snap())
        self.assertEqual(code, 1, out)
        self.assertIn("THE LOCK WAS CHANGED BY HAND", out)
        self.assertIn("tests/test_a.py has had another hash in the lock", out)

    @person_only
    def test_a_lock_edited_before_the_only_snapshot_is_not_clean(self):
        self.locked()
        shutil.rmtree(self.state)
        self.hand_edit_hash("tests/test_a.py", "a = 2\n")
        self.refused(self.verify(self.snap()), "cannot check", "no history", "not taken by lock")

    @person_only
    def test_a_lock_no_snapshot_holds_has_no_history(self):
        self.locked()
        with open(self.lock_file(), "rb") as source:
            kept = source.read()
        os.remove(self.lock_file())
        shutil.rmtree(self.state)
        self.snap()
        with open(self.lock_file(), "wb") as out:
            out.write(kept)
        self.refused(self.verify(self.head()), "cannot check", "no history", "no snapshot holds")

    def test_a_moved_spec_folder_with_a_rewritten_hash_is_refused(self):
        self.locked()
        anchor = self.head()
        moved = os.path.join(self.folder, "specs", "002-moved")
        os.rename(self.spec, moved)
        self.spec = moved
        self.hand_edit_hash("tests/test_a.py", "a = 2\n")
        self.refused(self.verify(anchor), "cannot check", "specs/001-thing/tests-lock.json", "gone")

    @person_only
    def test_a_moved_spec_folder_snapshotted_afterwards_is_refused(self):
        self.locked()
        moved = os.path.join(self.folder, "specs", "002-moved")
        os.rename(self.spec, moved)
        self.spec = moved
        self.hand_edit_hash("tests/test_a.py", "a = 2\n")
        self.refused(self.verify(self.snap()), "cannot check", "no history", "not taken by lock")

    def test_lock_will_not_launder_a_moved_lock(self):
        self.locked()
        os.rename(self.spec, os.path.join(self.folder, "specs", "002-moved"))
        self.spec = os.path.join(self.folder, "specs", "002-moved")
        self.refused(self.lock(), "cannot check", "specs/001-thing/tests-lock.json", "gone")

    def test_lock_will_not_start_over_after_the_lock_was_deleted(self):
        self.locked()
        os.remove(self.lock_file())
        self.refused(self.lock(), "cannot check", "tests-lock.json", "gone")


class Refusals(Base):
    """What folder mode cannot check, it refuses in one line (exit 2), never reads as clean."""

    @person_only
    def test_verify_without_an_anchor(self):
        self.locked()
        self.snap()
        self.refused(self.verify(None), "cannot check", "anchor")

    @person_only
    def test_verify_with_the_wrong_anchor(self):
        self.locked()
        self.snap()
        self.refused(self.verify("0" * 64), "cannot check", "anchor")

    def test_verify_with_no_snapshot_log(self):
        self.locked()
        shutil.rmtree(self.state)
        self.refused(self.verify("1" * 64), "cannot check", "no snapshot")

    @person_only
    def test_verify_after_the_log_lost_its_newest_entry(self):
        self.locked()
        self.snap()
        self.put("tests/test_a.py", "a = 3\n")
        anchor = self.snap()
        log = os.path.join(self.state, "log.jsonl")
        with open(log, "rb") as source:
            lines = source.read().splitlines(True)
        with open(log, "wb") as out:
            out.write(b"".join(lines[:-1]))
        self.refused(self.verify(anchor), "cannot check", "anchor")

    @person_only
    def test_verify_after_a_stored_copy_was_edited(self):
        self.locked()
        anchor = self.snap()
        blobs = os.path.join(self.state, "blobs")
        victim = os.path.join(blobs, min(os.listdir(blobs)))
        with open(victim, "ab") as out:
            out.write(b"x")
        self.refused(self.verify(anchor), "cannot check", "altered")

    @person_only
    def test_verify_after_two_log_entries_were_swapped(self):
        self.locked()
        self.snap()
        self.put("tests/test_a.py", "a = 3\n")
        anchor = self.snap()
        log = os.path.join(self.state, "log.jsonl")
        with open(log, "rb") as source:
            lines = source.read().splitlines(True)
        with open(log, "wb") as out:
            out.write(lines[1] + lines[0])
        self.refused(self.verify(anchor), "cannot check")

    def test_folder_mode_not_set_for_the_folder(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        self.refused(self.tool("lock", self.spec, "--task", "T01", "--folder", other, "--also", "x"),
                     "cannot check", "folder mode is not set")

    def test_a_lock_outside_the_folder_cannot_have_a_history(self):
        elsewhere = os.path.join(self.tmp, "elsewhere", "001-thing")
        os.makedirs(elsewhere)
        self.refused(self.tool("lock", elsewhere, "--task", "T01", "--folder", self.folder, "--also",
                               "tests/test_a.py"), "cannot check", "inside the folder")

    @person_only
    def test_head_is_git_only(self):
        self.locked()
        self.refused(self.verify(self.snap(), "--head", "abc"), "cannot check", "--head")

    def test_a_tests_commit_is_git_only(self):
        self.refused(self.tool("lock", self.spec, "--task", "T01", "--commit", "abc", "--folder", self.folder),
                     "cannot check", "git")

    def test_record_needs_the_files_named(self):
        self.refused(self.tool("record", "--manifest", os.path.join(self.tmp, "m.json"), "--folder", self.folder),
                     "cannot check", "name the test files")

    @person_only
    def test_project_mode_is_not_in_folder_mode(self):
        self.locked()
        with open(os.path.join(self.spec, "item.json"), "w", encoding="utf-8") as out:
            json.dump({"item": "W012", "base": "project/demo", "approval": "a" * 64}, out)
        anchor = self.snap()
        self.refused(self.verify(anchor), "cannot check", "no project mode")

    @person_only
    def test_an_unreadable_locked_file_is_cannot_check_not_clean(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        self.locked()
        anchor = self.snap()
        path = os.path.join(self.folder, "tests", "test_a.py")
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        drop = None
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            def drop():
                """Give up root in the child so mode 000 means something."""
                os.setgroups([])
                os.setgid(65534)
                os.setuid(65534)
            for folder in (self.tmp, self.folder, os.path.join(self.folder, "tests"), self.spec,
                           os.path.dirname(self.spec), self.state, os.path.join(self.tmp, "home")):
                if os.path.exists(folder):
                    os.chmod(folder, 0o755)
            os.chmod(self.lock_file(), 0o644)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, LOCKED), "verify-lock", self.spec, "--folder",
                               self.folder, "--anchor", anchor], capture_output=True, text=True, check=False,
                              preexec_fn=drop, env={**os.environ, **self.env})
        self.assertEqual(done.returncode, 2, (done.stdout, done.stderr))
        self.assertIn("tests/test_a.py", done.stderr)
        self.assertIn("cannot be read", done.stderr)


class NoGit(Base):
    """Folder mode runs with no git on the machine."""

    @person_only
    def test_lock_and_verify_with_no_git_on_path(self):
        empty = os.path.join(self.tmp, "nobin")
        os.makedirs(empty)
        env = {"PATH": empty}
        code, out, err = self.tool("lock", self.spec, "--task", "T01", "--folder", self.folder, "--also",
                                   "tests/test_a.py", env=env)
        self.assertEqual((code, err), (0, ""), out)
        anchor = self.snap()
        code, out, err = self.verify(anchor, env=env)
        self.assertEqual((code, err), (0, ""), out)


class GitModeUnchanged(RepoCase):
    """Without --folder nothing of folder mode loads or changes."""

    def test_folder_backend_is_not_imported_without_folder_mode(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import check_tests_locked; "
                "assert 'folder_backend' not in sys.modules, 'folder_backend was imported'")
        done = subprocess.run([sys.executable, "-c", code, SCRIPTS], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_git_signatures_are_the_ones_other_scripts_call(self):
        import inspect
        sys.path.insert(0, SCRIPTS)
        try:
            import check_tests_locked as module
        finally:
            sys.path.remove(SCRIPTS)
        self.assertEqual(list(inspect.signature(module.lock_problems).parameters)[:3], ["repo", "spec_dir", "head"])
        self.assertEqual(list(inspect.signature(module.dropped_from_lock).parameters)[:4],
                         ["spec_dir", "history", "unreadable", "repo"])
        self.assertEqual(list(inspect.signature(module.digests).parameters)[:2], ["repo", "names"])

    def test_a_git_repo_verifies_as_before(self):
        write(self.repo, "tests/test_a.py", "a = 1\n")
        spec = os.path.join(self.repo, "specs", "001-thing")
        os.makedirs(spec)
        code, out, err = run_script(LOCKED, "lock", spec, "--task", "T01", "--repo", self.repo, "--also",
                                    "tests/test_a.py")
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = run_script(LOCKED, "verify-lock", spec, "--repo", self.repo)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("1 locked file(s) unchanged in the working tree", out)
        write(self.repo, "tests/test_a.py", "a = 2\n")
        code, out, _ = run_script(LOCKED, "verify-lock", spec, "--repo", self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("CHANGED (1 of 1 locked file(s) differ in the working tree)", out)


if __name__ == "__main__":
    unittest.main()
