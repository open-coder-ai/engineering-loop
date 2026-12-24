"""Tests for the project lock: project-add, project-sync, project mode in verify-lock and project_lock_problems."""
import hashlib
import json
import os
import sys
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
from seal_helpers import approve_for  # noqa: E402

TEST_A, TEST_B = "tests/test_a.py", "tests/test_b.py"
BODY_A, BODY_B = "assert a() == 1\n", "assert b() == 1\n"
SCRIPT = "check_tests_locked.py"


def sha(text):
    """Return the sha256 of a text."""
    return hashlib.sha256(text.encode()).hexdigest()


class ProjectCase(RepoCase):
    """A production repo with two committed tests and a project folder with item W001 locked in 001-a."""

    def setUp(self):
        """Commit the tests, create the project folder and lock W001's test in its spec folder."""
        super().setUp()
        write(self.repo, TEST_A, BODY_A)
        write(self.repo, TEST_B, BODY_B)
        self.tests = self.commit("tests")
        self.specs, self.project = self.specs_repo()
        self.project_dir = os.path.join(self.project, "project")
        self.lock_file = os.path.join(self.project_dir, "tests-lock.json")
        self.first = self.item("001-a", "W001", TEST_A)

    def item(self, folder, item_id, test):
        """Create an item's spec folder with its item.json and a lock of one test; return the folder."""
        spec = os.path.join(self.project, folder)
        os.makedirs(spec)
        write(spec, "item.json", json.dumps({"item": item_id, "base": "project/demo", "approval": "a" * 64}))
        code, out, err = run_script(SCRIPT, "lock", spec, "--task", "T01", "--also", test, "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        return spec

    def status(self, **states):
        """Write status.json with each given item's state and spec folder."""
        items = {name: {"state": state, "spec": folder} for name, (state, folder) in states.items()}
        write(self.project_dir, "status.json", json.dumps({"items": items}))

    def add(self, spec):
        """Run project-add for a spec folder."""
        return run_script(SCRIPT, "project-add", spec)

    def verify(self, spec, *extra):
        """Run verify-lock for a spec folder."""
        return run_script(SCRIPT, "verify-lock", spec, "--repo", self.repo, *extra)

    def project_lock(self):
        """Return the project lock as written."""
        with open(self.lock_file, encoding="utf-8") as handle:
            return json.load(handle)

    def edit(self, name, body):
        """Rewrite a test in the production repo and commit it; return the commit."""
        write(self.repo, name, body)
        return self.commit(f"edit {name}")

    def save(self, message):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)


class ProjectAdd(ProjectCase):
    """project-add copies an item's lock entries into the project lock."""

    def test_add_copies_the_entries_under_the_item(self):
        code, out, err = self.add(self.first)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.project_lock()["tasks"], {"W001:T01": {"files": {TEST_A: sha(BODY_A)}}})

    def test_adding_twice_is_a_no_op(self):
        self.add(self.first)
        with open(self.lock_file, "rb") as handle:
            before = handle.read()
        code, out, _ = self.add(self.first)
        self.assertEqual(code, 0)
        self.assertIn("nothing added", out)
        with open(self.lock_file, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_a_single_run_has_no_project_lock_to_add_to(self):
        spec = os.path.join(self.project, "002-single")
        os.makedirs(spec)
        run_script(SCRIPT, "lock", spec, "--task", "T01", "--also", TEST_B, "--repo", self.repo)
        code, _, err = self.add(spec)
        self.assertEqual(code, 2)
        self.assertIn("item.json", err)
        self.assertFalse(os.path.exists(self.lock_file))

    def test_an_item_with_other_content_for_a_locked_file_and_no_correction_is_refused(self):
        self.add(self.first)
        second = os.path.join(self.project, "002-b")
        os.makedirs(second)
        write(second, "item.json", json.dumps({"item": "W002", "base": "project/demo", "approval": "a" * 64}))
        self.edit(TEST_A, "assert True\n")
        approve_for(self, second, self.repo, ["--approved-by", "reviewer-agent"])
        run_script(SCRIPT, "lock", second, "--task", "T01", "--also", TEST_A, "--repo", self.repo, "--reason", "r",
                   "--approved-by", "reviewer-agent")
        with open(os.path.join(second, "tests-lock.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        data["changes"] = []
        write(second, "tests-lock.json", json.dumps(data))
        code, out, _ = self.add(second)
        self.assertEqual(code, 1)
        self.assertIn(TEST_A, out)
        self.assertEqual(self.project_lock()["tasks"]["W001:T01"]["files"][TEST_A], sha(BODY_A))


class ProjectSync(ProjectCase):
    """project-sync adds what merged items are missing."""

    def test_sync_adds_a_merged_item_and_is_a_no_op_the_second_time(self):
        second = self.item("002-b", "W002", TEST_B)
        self.status(W001=("merged", "001-a"), W002=("merged", "002-b"))
        code, out, err = run_script(SCRIPT, "project-sync", self.project_dir)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["W001:T01", "W002:T01"])
        with open(self.lock_file, "rb") as handle:
            before = handle.read()
        code, out, _ = run_script(SCRIPT, "project-sync", self.project_dir)
        self.assertEqual((code, "nothing to add" in out), (0, True))
        with open(self.lock_file, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertTrue(second)

    def test_sync_repairs_a_missing_entry_and_leaves_unmerged_items_out(self):
        self.item("002-b", "W002", TEST_B)
        self.status(W001=("merged", "001-a"), W002=("running", "002-b"))
        run_script(SCRIPT, "project-sync", self.project_dir)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["W001:T01"])

    def test_sync_with_no_status_or_no_merged_item_writes_nothing(self):
        code, out, _ = run_script(SCRIPT, "project-sync", self.project_dir)
        self.assertEqual((code, "nothing to add" in out), (0, True))
        self.assertFalse(os.path.exists(self.lock_file))

    def test_sync_ignores_a_spec_whose_item_json_names_another_item(self):
        self.status(W009=("merged", "001-a"))
        run_script(SCRIPT, "project-sync", self.project_dir)
        self.assertFalse(os.path.exists(self.lock_file))


class ProjectVerify(ProjectCase):
    """verify-lock in project mode refuses an item that edits an earlier item's locked test."""

    def setUp(self):
        """Merge W001 into the project lock and start W002."""
        super().setUp()
        self.add(self.first)
        self.second = self.item("002-b", "W002", TEST_B)

    def test_an_untouched_earlier_test_passes(self):
        code, out, err = self.verify(self.second)
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 project-locked file(s) unchanged", out)

    def test_an_edited_earlier_test_is_refused_in_the_working_tree_and_at_head(self):
        head = self.edit(TEST_A, "assert True\n")
        for extra in ((), ("--head", head)):
            code, out, _ = self.verify(self.second, *extra)
            self.assertEqual(code, 1, out)
            self.assertIn("PROJECT LOCK CHANGED", out)
            self.assertIn(f"- {TEST_A} differs from the project tests lock", out)

    def test_a_deleted_earlier_test_is_refused(self):
        os.remove(os.path.join(self.repo, TEST_A))
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1)
        self.assertIn("no longer a regular file", out)

    def test_an_entry_removed_from_the_committed_project_lock_is_refused(self):
        self.save("project lock")
        os.remove(self.lock_file)
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("was committed in the specs repo and is gone", out)

    def test_a_project_lock_that_is_not_a_lock_is_a_finding(self):
        write(self.project_dir, "tests-lock.json", "[]")
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1)
        self.assertIn("not a project tests lock", out)

    def test_a_single_run_is_unchanged(self):
        spec = os.path.join(self.project, "003-single")
        os.makedirs(spec)
        run_script(SCRIPT, "lock", spec, "--task", "T01", "--also", TEST_B, "--repo", self.repo)
        self.edit(TEST_A, "assert True\n")
        code, out, _ = self.verify(spec)
        self.assertEqual(code, 0, out)
        self.assertNotIn("project", out)

    def test_the_exported_function_returns_finding_lines(self):
        self.assertEqual(check_tests_locked.project_lock_problems(self.repo, self.project_dir, None), [])
        self.edit(TEST_A, "assert True\n")
        found = check_tests_locked.project_lock_problems(self.repo, self.project_dir, None)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith(TEST_A))


class ProjectCorrection(ProjectCase):
    """A correction of an earlier item's test needs a reason and an approver that did not write the code."""

    def setUp(self):
        """Merge W001 into the project lock and start W002, which corrects W001's test."""
        super().setUp()
        self.add(self.first)
        self.second = self.item("002-b", "W002", TEST_B)
        self.edit(TEST_A, "assert a() == 2\n")

    def correct(self, approver="reviewer-agent"):
        """Lock the corrected earlier test in the second item with a reason and an approver."""
        approve_for(self, self.second, self.repo, ["--approved-by", approver])
        return run_script(SCRIPT, "lock", self.second, "--task", "T02", "--also", TEST_A, "--repo", self.repo,
                          "--reason", "the test was wrong", "--approved-by", approver)

    def test_an_edit_with_no_recorded_correction_is_refused(self):
        self.assertEqual(self.verify(self.second)[0], 1)

    def test_a_correction_from_the_implementer_is_refused(self):
        code, out, _ = self.correct("implementer")
        self.assertEqual(code, 1)
        self.assertIn("cannot approve", out)

    def test_a_lock_without_a_reason_is_refused(self):
        code, out, _ = run_script(SCRIPT, "lock", self.second, "--task", "T02", "--also", TEST_A, "--repo", self.repo)
        self.assertEqual(code, 1)
        self.assertIn("already locked with other content", out)

    def test_an_approved_correction_passes_and_project_add_moves_the_lock_on(self):
        self.assertEqual(self.correct()[0], 0)
        code, out, err = self.verify(self.second)
        self.assertEqual(code, 0, out + err)
        code, out, err = self.add(self.second)
        self.assertEqual(code, 0, out + err)
        lock = self.project_lock()
        self.assertEqual(lock["tasks"]["W001:T01"]["files"][TEST_A], sha("assert a() == 2\n"))
        self.assertEqual([change["from"] for change in lock["changes"]], [sha(BODY_A)])
        third = self.item("003-c", "W003", TEST_B)
        self.assertEqual(self.verify(third)[0], 0)
        self.edit(TEST_A, "assert True\n")
        self.assertEqual(self.verify(third)[0], 1)

    def test_a_hand_edited_project_lock_hash_is_refused(self):
        self.save("project lock")
        lock = self.project_lock()
        lock["tasks"]["W001:T01"]["files"][TEST_A] = sha("assert a() == 2\n")
        write(self.project_dir, "tests-lock.json", json.dumps(lock))
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("no approved change recorded", out)

    def test_a_correction_committed_in_the_first_version_of_the_lock_passes(self):
        self.assertEqual(self.correct()[0], 0)
        self.save("lock with a correction")
        code, out, err = self.verify(self.second)
        self.assertEqual(code, 0, out + err)

    def test_a_forged_correction_from_a_hash_the_project_never_held_is_refused(self):
        self.assertEqual(self.correct()[0], 0)
        path = os.path.join(self.second, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data["changes"][0]["from"] = "1" * 64
        write(self.second, "tests-lock.json", json.dumps(data))
        self.save("forged lock")
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("starts from a hash the lock never held first", out)


class MergedItemsAreInTheProjectLock(ProjectCase):
    """An earlier item whose locked tests reached the checked head must be in the project lock."""

    def setUp(self):
        """Start W002 after W001, and commit W001's lock in the specs repo."""
        super().setUp()
        self.second = self.item("002-b", "W002", TEST_B)
        self.save("locks")

    def test_a_squash_merged_item_missing_from_the_project_lock_is_refused_until_it_is_added(self):
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("W001 (001-a) is merged but its tests are not in the project lock", out)
        self.assertEqual(self.add(self.first)[0], 0)
        self.assertEqual(self.verify(self.second)[0], 0)

    def test_a_status_that_says_unmerged_does_not_hide_a_merged_item(self):
        self.status(W001=("failed", "001-a"))
        self.assertEqual(self.verify(self.second)[0], 1)

    def test_an_item_whose_tests_never_reached_the_head_is_silent(self):
        self.add(self.first)
        self.add(self.second)
        failed = os.path.join(self.project, "003-c")
        os.makedirs(failed)
        write(failed, "item.json", json.dumps({"item": "W003", "base": "project/demo", "approval": "a" * 64}))
        write(failed, "tests-lock.json", json.dumps({"tasks": {"T01": {"files": {TEST_A: sha("never merged\n")}}}}))
        self.save("failed item lock")
        fourth = self.item("004-d", "W004", TEST_B)
        code, out, _ = self.verify(fourth)
        self.assertEqual(code, 0, out)

    def entry(self, state, base, spec="001-a"):
        """Write status.json with W001 in a state, started at base, as the driver records it."""
        write(self.project_dir, "status.json", json.dumps({"items": {"W001": {"state": state, "spec": spec,
                                                                              "base": base}}}))

    def test_a_parked_item_whose_lock_holds_an_unchanged_existing_test_is_silent(self):
        self.entry("parked", self.tests)  # dry run 8: TEST_A was on the branch before W001 started
        code, out, err = self.verify(self.second)
        self.assertEqual(code, 0, out + err)

    def test_a_merged_item_whose_lock_holds_an_unchanged_existing_test_is_still_refused(self):
        self.entry("merged", self.tests)
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("W001 (001-a) is merged but its tests are not in the project lock", out)

    def test_a_parked_item_whose_new_test_reached_the_head_is_refused(self):
        self.entry("parked", self.tests)
        self.edit(TEST_A, "assert a() == 3\n")
        os.remove(os.path.join(self.first, "tests-lock.json"))
        self.assertEqual(run_script(SCRIPT, "lock", self.first, "--task", "T01", "--also", TEST_A,
                                    "--repo", self.repo)[0], 0)
        self.save("W001 locks its new test")
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("W001 (001-a) is merged but its tests are not in the project lock", out)

    def test_a_merged_status_for_another_spec_folder_does_not_count(self):
        self.entry("merged", self.tests, spec="009-z")
        code, out, err = self.verify(self.second)
        self.assertEqual(code, 0, out + err)

    def test_an_item_with_no_committed_lock_is_silent(self):
        self.git("rm", "-q", "-r", "--cached", "001-a", repo=self.project)
        self.git("commit", "-q", "-m", "drop", repo=self.specs)
        self.assertEqual(self.verify(self.second)[0], 0)

    def test_an_earlier_item_whose_committed_lock_does_not_parse_is_a_finding(self):
        write(self.first, "tests-lock.json", "{ not a lock\n")
        self.save("broken lock")
        code, out, _ = self.verify(self.second)
        self.assertEqual(code, 1, out)
        self.assertIn("W001 (001-a) has a committed tests lock that cannot be read", out)

    def test_a_single_run_is_silent(self):
        spec = os.path.join(self.project, "003-single")
        os.makedirs(spec)
        run_script(SCRIPT, "lock", spec, "--task", "T01", "--also", TEST_B, "--repo", self.repo)
        code, out, _ = self.verify(spec)
        self.assertEqual((code, "project" in out), (0, False), out)


if __name__ == "__main__":
    unittest.main()
