"""FM-4c: the project tests lock reads in a recorded folder, answered from the chained snapshots; git mode unchanged."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from ctl_patch import patch_locked

from helpers import RepoCase, SCRIPTS, person_only, run_script, write

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
import folder_backend  # noqa: E402
import folder_lock  # noqa: E402
import folder_lock_check  # noqa: E402
import project_run  # noqa: E402
import project_unpark  # noqa: E402

TEST_A, TEST_B, TEST_C, NOTES = "tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "notes.txt"
V1, V2, V3 = "assert a() == 1\n", "assert a() == 2\n", "assert a() == 3\n"


def sha(text):
    """Return the sha256 of a text."""
    return hashlib.sha256(text.encode()).hexdigest()


def lock_text(files, task="T01"):
    """Return the text of a tests lock that holds the files as one task's."""
    return json.dumps({"tasks": {task: {"files": {name: sha(body) for name, body in files.items()}}}, "changes": []})


class FolderCase(unittest.TestCase):
    """A recorded plain folder with one snapshot of two tests, and a specs folder with items 001-a and 002-b."""

    def setUp(self):
        """Record the folder, take snapshot 1 and make the specs folder; ctx is the driver's context for it."""
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="el-fl-"))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.proj, self.specs, self.state = (os.path.join(self.base, name) for name in ("proj", "specs", "state"))
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.base, "home"), "GIT_CEILING_DIRECTORIES": self.base}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        os.makedirs(self.proj)
        os.makedirs(self.specs)
        code, _, error = run_script("loop_paths.py", "set", "--folder", self.proj, "--specs-folder", self.specs,
                                    "--state", self.state, env=self.env)
        self.assertEqual(code, 0, error)
        write(self.proj, TEST_A, V1)
        write(self.proj, TEST_B, "assert b() == 1\n")
        write(self.proj, NOTES, "notes\n")
        self.folder = os.path.join(self.specs, "proj")
        self.project_dir = os.path.join(self.folder, "project")
        self.first, self.second = os.path.join(self.folder, "001-a"), os.path.join(self.folder, "002-b")
        os.makedirs(self.project_dir)
        for spec, item in ((self.first, "W001"), (self.second, "W002")):
            write(spec, "item.json", json.dumps({"item": item, "base": "project/demo", "approval": "a" * 64}))
        self.ctx = {"production": self.proj, "layout": 1, "project_dir": self.project_dir, "specs": self.specs,
                    "folder": self.folder, "state": None}
        self.start = self.snapshot("start")

    def snapshot(self, label):
        """Snapshot the project folder and return the new chain head, the name of that snapshot."""
        code, out, error = run_script("folder_backend.py", "--state", self.state, "snapshot", self.proj, "--label",
                                      label)
        self.assertEqual(code, 0, out + error)
        code, out, error = run_script("folder_backend.py", "--state", self.state, "head")
        self.assertEqual((code, error), (0, ""))
        return out.strip()

    def edit(self, name, body, label="edit"):
        """Rewrite a file of the project folder and snapshot it; return that snapshot."""
        write(self.proj, name, body)
        return self.snapshot(label)

    def project_lock(self, files):
        """Write the project lock holding the files (name: body) as an earlier item's."""
        write(self.project_dir, "tests-lock.json", lock_text(files, "W001:T01"))

    def item_lock(self, spec, files):
        """Write an item's tests lock."""
        write(spec, "tests-lock.json", lock_text(files))


class Active(FolderCase):
    """The switch: a recorded folder reads snapshots, a git repo never does."""

    @person_only
    def test_a_recorded_folder_is_active_and_a_stranger_is_not(self):
        self.assertTrue(folder_lock.active(self.ctx))
        self.assertFalse(folder_lock.active({**self.ctx, "production": self.base}))


class LockedTestChanged(FolderCase):
    """A locked test edited between two snapshots is reported at the next stage end."""

    def setUp(self):
        """Lock test A in the project lock."""
        super().setUp()
        self.project_lock({TEST_A: V1})

    @person_only
    def test_a_locked_test_edited_between_two_snapshots_is_reported(self):
        edited = self.edit(TEST_A, V2)
        self.assertEqual(project_run.locked_test_changed(self.ctx, self.second, self.start, edited), TEST_A)

    @person_only
    def test_an_unlocked_file_edited_is_not_reported(self):
        edited = self.edit(NOTES, "more notes\n")
        self.assertIsNone(project_run.locked_test_changed(self.ctx, self.second, self.start, edited))

    @person_only
    def test_an_edit_before_the_range_is_not_reported(self):
        self.edit(TEST_A, V2)
        later = self.snapshot("nothing changed")
        self.assertIsNone(project_run.locked_test_changed(self.ctx, self.second, later, later))

    @person_only
    def test_a_locked_test_deleted_in_the_range_is_reported(self):
        os.remove(os.path.join(self.proj, TEST_A))
        self.assertEqual(project_run.locked_test_changed(self.ctx, self.second, self.start, self.snapshot("rm")),
                         TEST_A)

    @person_only
    def test_a_snapshot_the_chain_does_not_hold_is_refused(self):
        with self.assertRaises(project_run.Refused):
            project_run.locked_test_changed(self.ctx, self.second, self.start, "f" * 64)

    @person_only
    def test_a_range_that_runs_backwards_is_refused(self):
        edited = self.edit(TEST_A, V2)
        with self.assertRaises(project_run.Refused):
            project_run.locked_test_changed(self.ctx, self.second, edited, self.start)

    @person_only
    def test_an_unreadable_locked_file_counts_as_changed(self):
        path = os.path.join(self.proj, TEST_A)
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        if os.access(path, os.R_OK):
            self.skipTest("this account reads a file with no permission")
        edited = self.snapshot("unreadable")
        self.assertEqual(project_run.locked_test_changed(self.ctx, self.second, self.start, edited), TEST_A)


    @person_only
    def test_a_file_a_snapshot_could_not_read_counts_as_changed(self):
        edited = self.edit(NOTES, "x\n")
        with mock.patch.object(folder_backend, "unreadable_of", return_value=[TEST_A]):
            self.assertEqual(project_run.locked_test_changed(self.ctx, self.second, self.start, edited), TEST_A)

    def approved(self, to):
        """Write the second item's lock with an approved change of test A from its first content to `to`."""
        change = {"task": "T01", "file": TEST_A, "from": sha(V1), "to": sha(to), "reason": "the test was wrong",
                  "approved_by": "reviewer-agent"}
        write(self.second, "tests-lock.json", json.dumps({"tasks": {"T01": {"files": {TEST_A: sha(to)}}},
                                                          "changes": [change]}))

    @person_only
    def test_a_person_accepting_the_lock_covers_only_the_change_it_approves(self):
        edited = self.edit(TEST_A, V2)
        with mock.patch.object(project_unpark, "accepted", return_value=True):
            self.approved(V2)
            self.assertIsNone(project_run.locked_test_changed(self.ctx, self.second, self.start, edited))
            self.approved(V3)  # approves some other content than the snapshot holds
            self.assertEqual(project_run.locked_test_changed(self.ctx, self.second, self.start, edited), TEST_A)

    @person_only
    def test_an_approved_change_nobody_accepted_still_parks(self):
        edited = self.edit(TEST_A, V2)
        self.approved(V2)
        self.assertEqual(project_run.locked_test_changed(self.ctx, self.second, self.start, edited), TEST_A)


class UnlockedTests(FolderCase):
    """A test file the item adds or changes that no lock holds is listed."""

    @person_only
    def test_an_added_test_no_lock_holds_is_listed_and_a_locked_one_is_not(self):
        self.project_lock({TEST_A: V1})
        write(self.proj, "tests/test_new.py", "assert 1\n")
        write(self.proj, "tests/test_held.py", "assert 2\n")
        commit = self.snapshot("add")
        item = json.loads(lock_text({"tests/test_held.py": "assert 2\n"}))
        self.assertEqual(project_run.unlocked_tests(self.ctx, self.second, item, self.start, commit),
                         ["tests/test_new.py"])

    @person_only
    def test_a_changed_test_is_listed_but_a_changed_note_is_not(self):
        write(self.proj, NOTES, "changed\n")
        commit = self.edit(TEST_B, "assert b() == 5\n")
        self.assertEqual(project_run.unlocked_tests(self.ctx, self.second, None, self.start, commit), [TEST_B])

    @person_only
    def test_a_deleted_test_is_not_listed(self):
        os.remove(os.path.join(self.proj, TEST_B))
        self.assertEqual(project_run.unlocked_tests(self.ctx, self.second, None, self.start, self.snapshot("rm")), [])


class FirstCommitted(FolderCase):
    """A lock rewritten after the test was snapshotted shows as the content first snapshotted."""

    @person_only
    def test_a_lock_that_names_the_first_snapshotted_content_is_clean(self):
        commit = self.edit(TEST_A, V2)
        lock = json.loads(lock_text({TEST_A: V2}))
        self.assertEqual(project_run.first_committed(self.ctx, lock, self.start, commit), {})

    @person_only
    def test_a_lock_rewritten_to_a_later_content_names_the_first_one(self):
        self.edit(TEST_A, V2)
        commit = self.edit(TEST_A, V3)
        lock = json.loads(lock_text({TEST_A: V3}))
        self.assertEqual(project_run.first_committed(self.ctx, lock, self.start, commit), {TEST_A: sha(V2)})

    @person_only
    def test_a_file_the_range_never_touches_is_not_found(self):
        commit = self.edit(NOTES, "x\n")
        lock = json.loads(lock_text({TEST_A: V2}))
        self.assertEqual(project_run.first_committed(self.ctx, lock, self.start, commit), {})

    @person_only
    def test_a_snapshot_that_deletes_the_file_holds_no_content(self):
        os.remove(os.path.join(self.proj, TEST_A))
        self.snapshot("rm")
        commit = self.edit(TEST_A, V3)
        lock = json.loads(lock_text({TEST_A: V3}))
        self.assertEqual(project_run.first_committed(self.ctx, lock, self.start, commit), {})


    @person_only
    def test_a_deleted_file_a_snapshot_could_not_read_is_refused_not_clean(self):
        os.remove(os.path.join(self.proj, TEST_A))
        commit = self.snapshot("rm")
        with mock.patch.object(folder_backend, "unreadable_of", return_value=[TEST_A]):
            with self.assertRaises(project_run.Refused):
                project_run.first_committed(self.ctx, json.loads(lock_text({TEST_A: V1})), self.start, commit)


class Park(FolderCase):
    """tests_lock_park judges the lock the specs folder holds against the snapshots."""

    def park(self, commit):
        """Return tests_lock_park's answer for the second item at a snapshot."""
        return project_run.tests_lock_park(self.ctx, "W002", {}, self.second, self.start, commit)

    @person_only
    def test_a_lock_rewritten_after_the_test_was_snapshotted_parks(self):
        self.edit(TEST_A, V2)
        commit = self.edit(TEST_A, V3)
        self.item_lock(self.second, {TEST_A: V3})  # rewritten to the final content after the first snapshot
        held = self.park(commit)
        self.assertIsNotNone(held)
        self.assertIn(TEST_A, held)
        self.assertIn("a person must look", held)

    @person_only
    def test_a_lock_that_names_the_first_snapshotted_content_does_not_park(self):
        commit = self.edit(TEST_A, V2)
        self.item_lock(self.second, {TEST_A: V2})
        self.assertIsNone(self.park(commit))

    @person_only
    def test_a_new_test_with_no_lock_in_the_specs_folder_parks_naming_it(self):
        held = self.park(self.edit("tests/test_new.py", "assert 1\n"))
        self.assertIn("tests/test_new.py", held)
        self.assertIn("no committed tests lock", held)

    @person_only
    def test_an_item_that_changed_no_test_and_has_no_lock_does_not_park(self):
        self.assertIsNone(self.park(self.edit(NOTES, "x\n")))

    @person_only
    def test_an_unreadable_lock_parks(self):
        write(self.second, "tests-lock.json", "{not a lock")
        self.assertIn("not a lock", self.park(self.edit(NOTES, "x\n")))

    @person_only
    def test_the_lock_is_read_from_the_specs_folder_without_git(self):
        with patch_locked("committed_lock_bytes", side_effect=AssertionError("git read")):
            self.item_lock(self.second, {TEST_A: V1})
            self.park(self.edit(NOTES, "x\n"))


class ProjectLockProblems(FolderCase):
    """lock_refusal and project_lock_problems: the live folder or a snapshot against what earlier items locked."""

    def setUp(self):
        """Lock test A in the project lock."""
        super().setUp()
        self.project_lock({TEST_A: V1})

    @person_only
    def test_an_edited_locked_test_at_a_snapshot_is_a_finding(self):
        edited = self.edit(TEST_A, V2)
        found = project_run.lock_refusal(self.ctx, self.second, edited)
        self.assertIn(f"{TEST_A} differs from the project tests lock", found)

    @person_only
    def test_unchanged_tests_are_clean_and_the_findings_are_those_git_gives(self):
        self.assertIsNone(project_run.lock_refusal(self.ctx, self.second, self.start))
        self.assertIsNone(project_run.lock_refusal(self.ctx, self.second, self.edit(NOTES, "x\n")))

    @person_only
    def test_the_live_folder_is_read_when_no_snapshot_is_named(self):
        write(self.proj, TEST_A, V2)
        found = folder_lock.project_lock_problems(self.proj, self.project_dir)
        self.assertEqual(len(found), 1)
        self.assertIn("differs", found[0])

    @person_only
    def test_a_removed_locked_test_is_no_longer_a_regular_file(self):
        os.remove(os.path.join(self.proj, TEST_A))
        found = folder_lock.project_lock_problems(self.proj, self.project_dir, self.snapshot("rm"))
        self.assertIn("is no longer a regular file", found[0])

    def absent_then_merged(self):
        """Lock a test W001 adds at snapshot 3; return (snapshot 2, snapshot 3): the test is absent at the first."""
        write(self.proj, NOTES, "second snapshot\n")
        before = self.snapshot("without it")
        merged = self.edit(TEST_C, V1)
        self.project_lock({TEST_C: V1})
        return before, merged

    @person_only
    def test_an_absent_test_of_an_item_merged_after_this_snapshot_is_excused(self):
        before, merged = self.absent_then_merged()
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": "merged", "commit": merged}}}))
        self.assertEqual(folder_lock.project_lock_problems(self.proj, self.project_dir, before), [])
        found = folder_lock.project_lock_problems(self.proj, self.project_dir, merged)
        self.assertEqual(found, [])

    @person_only
    def test_an_absent_test_with_no_record_of_its_item_merging_is_a_finding(self):
        before, _ = self.absent_then_merged()
        found = folder_lock.project_lock_problems(self.proj, self.project_dir, before)
        self.assertEqual(found, [f"{TEST_C} is no longer a regular file, and an earlier item locked it in the "
                                 "project lock"])

    @person_only
    def test_an_absent_test_an_earlier_snapshot_held_is_a_finding_even_when_its_item_merged_later(self):
        before, merged = self.absent_then_merged()
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": "merged", "commit": merged}}}))
        os.remove(os.path.join(self.proj, TEST_C))
        gone = self.snapshot("it was there and is gone")  # snapshot 4 held it before: not "not yet here"
        self.assertEqual(len(folder_lock.project_lock_problems(self.proj, self.project_dir, gone)), 1)

    @person_only
    def test_an_item_recorded_merged_at_or_before_the_snapshot_does_not_excuse_an_absence(self):
        before, _ = self.absent_then_merged()
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": "merged", "commit": before}}}))
        self.assertEqual(len(folder_lock.project_lock_problems(self.proj, self.project_dir, before)), 1)

    @person_only
    def test_content_an_earlier_snapshot_held_is_not_not_yet_here(self):
        os.remove(os.path.join(self.proj, TEST_A))
        gone = self.snapshot("gone")  # snapshot 2: test A, locked at its snapshot 1 content, is absent
        merged = self.edit(NOTES, "x\n")  # the item is said to merge at snapshot 3, after this one
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": "merged", "commit": merged}}}))
        self.assertEqual(len(folder_lock.project_lock_problems(self.proj, self.project_dir, gone)), 1)

    @person_only
    def test_the_live_folder_is_judged_against_the_newest_snapshot(self):
        _, merged = self.absent_then_merged()
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": "merged", "commit": merged}}}))
        os.remove(os.path.join(self.proj, TEST_C))  # merged at the newest snapshot, gone from the folder now
        self.assertEqual(len(folder_lock.project_lock_problems(self.proj, self.project_dir)), 1)

    @person_only
    def test_a_locked_file_a_snapshot_could_not_read_is_refused(self):
        with mock.patch.object(folder_backend, "unreadable_of", return_value=[TEST_A]):
            with self.assertRaises(project_run.Refused):
                folder_lock.project_lock_problems(self.proj, self.project_dir, self.start)

    def merged_unlocked(self, base):
        """Make item W001 look merged by its test reaching the folder, not by status; return the finding lines."""
        self.item_lock(self.first, {TEST_B: "assert b() == 1\n"})
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"base": base}}}))
        return project_run.lock_refusal(self.ctx, self.second, self.start)

    @person_only
    def test_a_locked_test_that_reached_the_folder_marks_its_item_merged(self):
        self.assertIn("run project-add 001-a", self.merged_unlocked("0" * 64))

    @person_only
    def test_a_locked_test_the_folder_held_at_the_items_base_marks_nothing(self):
        self.assertIsNone(self.merged_unlocked(self.start))  # test B was there before the item began

    @person_only
    def test_an_earlier_item_merged_but_missing_from_the_project_lock_is_found(self):
        self.item_lock(self.first, {TEST_B: "assert b() == 1\n"})
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": "merged", "spec": "001-a"}}}))
        found = project_run.lock_refusal(self.ctx, self.second, self.start)
        self.assertIn("W001 (001-a) is merged but its tests are not in the project lock: run project-add 001-a",
                      found)

    @person_only
    def test_an_unreadable_earlier_lock_is_found(self):
        write(self.first, "tests-lock.json", "{bad")
        self.assertIn("cannot be read", project_run.lock_refusal(self.ctx, self.second, self.start))

    @person_only
    def test_the_specs_folder_keeps_no_history_of_a_lock(self):
        history = folder_lock_check.history_of(self.second)
        self.assertEqual((history.locks_of(self.second), history.unreadable_in(self.second)), ([], False))


class ProjectAdd(FolderCase):
    """project_add and its driver call, in a folder."""

    @person_only
    def test_project_add_copies_an_items_lock_without_git(self):
        self.item_lock(self.first, {TEST_A: V1})
        code, out, error = run_script("check_tests_locked.py", "project-add", self.first, env=self.env)
        self.assertEqual(code, 0, out + error)
        with open(os.path.join(self.project_dir, "tests-lock.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["tasks"], {"W001:T01": {"files": {TEST_A: sha(V1)}}})

    @person_only
    def test_the_driver_records_the_lock_it_wrote_and_commits_nothing(self):
        self.item_lock(self.first, {TEST_A: V1})
        verified = project_run.spec_lock(self.first)
        with mock.patch.object(project_run, "check_pin"), mock.patch.object(project_run, "check_state"), \
                mock.patch.object(project_run, "mark_lock_update") as mark, \
                mock.patch.object(project_run, "record_state") as record, \
                mock.patch.object(project_run, "run_git", side_effect=AssertionError("git")):
            project_run.add_to_project_lock(self.ctx, self.first, "001-a", verified)
        path = os.path.join(self.project_dir, "tests-lock.json")
        record.assert_called_once_with(self.ctx, {"tests-lock.json": [project_run.sha256(path)]})
        self.assertEqual([call.args[1] for call in mark.call_args_list], ["001-a", None])


class GitMode(RepoCase):
    """A git production repo never reaches the folder reads."""

    def test_a_git_repo_is_not_active_and_the_git_functions_answer(self):
        write(self.repo, TEST_A, V1)
        first = self.commit("tests")
        write(self.repo, TEST_A, V2)
        second = self.commit("edit")
        specs, project = self.specs_repo()
        os.makedirs(os.path.join(project, "project"))
        write(os.path.join(project, "project"), "tests-lock.json", lock_text({TEST_A: V1}))
        ctx = {"production": self.repo, "layout": 1, "project_dir": os.path.join(project, "project")}
        spec = os.path.join(project, "001-a")
        self.assertFalse(folder_lock.active(ctx))
        with mock.patch.object(folder_lock, "Chain", side_effect=AssertionError("folder read")):
            self.assertEqual(project_run.locked_test_changed(ctx, spec, first, second), TEST_A)
            self.assertEqual(project_run.unlocked_tests(ctx, spec, None, first, second), [])  # A is project-locked
            self.assertEqual(project_run.first_committed(ctx, json.loads(lock_text({TEST_A: V1})), first, second),
                             {TEST_A: sha(V2)})
            self.assertIn("differs", project_run.lock_refusal(ctx, spec, second))


if __name__ == "__main__":
    unittest.main()
