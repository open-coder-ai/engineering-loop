"""Tests for check_tests_locked.py."""
import hashlib
import json
import os
import unittest

from helpers import RepoCase, run_script, write


class TestsLockedByCommit(RepoCase):
    """Small path: the tests commit is the lock."""

    def setUp(self):
        """Commit the tests."""
        super().setUp()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.tests = self.commit("[001] T01 tests: export")

    def locked(self, *extra):
        """Run the check against the tests commit."""
        return run_script("check_tests_locked.py", "check", "--commit", self.tests, "--repo", self.repo, *extra)

    def test_code_written_beside_the_tests_passes(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 0, out)
        self.assertIn("1 file(s) unchanged", out)

    def test_edited_test_fails(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)

    def test_deleted_test_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_export.py"))
        self.assertEqual(self.locked()[0], 1)

    def test_test_edited_in_a_later_commit_fails_with_head(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        head = self.commit("[001] T01: export")
        self.assertEqual(self.locked("--head", head)[0], 1)

    def test_unknown_commit_is_an_input_error(self):
        code, _, _ = run_script("check_tests_locked.py", "check", "--commit", "nope", "--repo", self.repo)
        self.assertEqual(code, 2)


class TestsLockedByManifest(RepoCase):
    """Full path: the tests are handed over uncommitted, so a manifest is the lock."""

    def setUp(self):
        """Hand over one new test file and one edited one, and record them."""
        super().setUp()
        write(self.repo, "tests/test_old.py", "assert old() == 1\n")
        self.commit("existing test")
        write(self.repo, "tests/test_old.py", "assert old() == 2\n")
        write(self.repo, "tests/test_new.py", "assert new() == 1\n")
        self.specs, self.project = self.specs_repo()
        write(self.project, "001-x/.run/handoff/T01/test-notes.md", "notes\n")
        self.manifest = os.path.join(self.project, "001-x/.run/handoff/T01/tests-lock.json")
        self.recorded = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)

    def locked(self):
        """Run the check against the manifest."""
        return run_script("check_tests_locked.py", "check", "--manifest", self.manifest, "--repo", self.repo)

    def test_record_takes_the_handed_over_files(self):
        code, out, _ = self.recorded
        self.assertEqual(code, 0, out)
        self.assertIn("recorded 2 file(s)", out)

    def test_code_written_beside_the_tests_passes(self):
        write(self.repo, "src/new.py", "def new(): return 1\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 0, out)

    def test_edited_new_test_fails(self):
        write(self.repo, "tests/test_new.py", "assert True\n")
        code, out, _ = self.locked()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_new.py", out)

    def test_reverted_existing_test_fails(self):
        write(self.repo, "tests/test_old.py", "assert old() == 1\n")
        self.assertEqual(self.locked()[0], 1)

    def test_deleted_test_fails(self):
        os.remove(os.path.join(self.repo, "tests/test_new.py"))
        self.assertEqual(self.locked()[0], 1)

    def test_record_with_nothing_handed_over_is_an_input_error(self):
        self.commit("everything")
        code, _, err = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)
        self.assertEqual(code, 2)
        self.assertIn("no test files", err)

    def test_broken_manifest_is_an_input_error(self):
        write(self.project, "001-x/.run/handoff/T01/tests-lock.json", "[]")
        self.assertEqual(self.locked()[0], 2)


class TestsLockKeptToTheMerge(RepoCase):
    """The lock kept in the spec folder: both paths, extra files, approved changes, and the comparison."""

    def setUp(self):
        """Commit a tests commit and prepare a spec folder."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        write(self.repo, "pytest.ini", "[pytest]\n")
        self.tests = self.commit("[001] T01 tests: export")

    def lock(self, *args):
        """Run lock for the spec folder."""
        return run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, *args)

    def verify(self, *args):
        """Run verify-lock for the spec folder."""
        return run_script("check_tests_locked.py", "verify-lock", self.spec, "--repo", self.repo, *args)

    def saved(self):
        """Return the lock file's content."""
        with open(os.path.join(self.spec, "tests-lock.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_small_path_locks_the_files_of_the_tests_commit(self):
        code, out, err = self.lock("--task", "T01", "--commit", self.tests)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(self.saved()["tasks"]["T01"]["files"]), ["pytest.ini", "tests/test_export.py"])
        self.assertEqual(self.verify()[0], 0)

    def test_full_path_locks_the_manifest_and_the_extra_files(self):
        write(self.repo, "tests/test_new.py", "assert new() == 1\n")
        write(self.repo, "tests/fixtures/rows.json", "[]\n")
        manifest = os.path.join(self.spec, ".run", "handoff", "T02", "tests-lock.json")
        run_script("check_tests_locked.py", "record", "--manifest", manifest, "--repo", self.repo, "tests/test_new.py")
        code, out, err = self.lock("--task", "T02", "--manifest", manifest, "--also", "tests/fixtures/rows.json")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(self.saved()["tasks"]["T02"]["files"]), ["tests/fixtures/rows.json", "tests/test_new.py"])

    def test_a_changed_locked_file_is_named_in_the_working_tree_and_at_a_commit(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert True\n")
        code, out, _ = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("- tests/test_export.py", out)
        self.assertEqual(self.verify("--head", self.tests)[0], 0)
        head = self.commit("[001] T01: export")
        self.assertEqual(self.verify("--head", head)[0], 1)

    def test_a_deleted_locked_file_counts_as_changed(self):
        self.lock("--task", "T01", "--commit", self.tests)
        os.remove(os.path.join(self.repo, "pytest.ini"))
        self.assertIn("- pytest.ini", self.verify()[1])

    def test_locking_a_file_again_with_other_content_needs_a_reason_and_an_approver(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        code, out, _ = self.lock("--task", "T02", "--commit", later)
        self.assertEqual(code, 1)
        self.assertIn("already locked with other content", out)
        self.assertEqual(self.lock("--task", "T02", "--commit", later, "--reason", "missing case")[0], 1)
        self.assertEqual(self.verify()[0], 1)

    def test_an_agent_that_writes_the_code_cannot_approve_the_change(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert True\n")
        later = self.commit("[001] T02 tests: weaker")
        for agent in ("implementer-agent", "builder-agent", "Implementer-Agent", "implementer agent", "BUILDER_AGENT",
                      "orchestrator", "Orchestrator Agent", "engineering-loop:implementer-agent",
                      "engineering-loop:builder-agent"):
            code, out, _ = self.lock("--task", "T02", "--commit", later, "--reason", "r", "--approved-by", agent)
            self.assertEqual(code, 1)
            self.assertIn("cannot approve", out)

    def test_an_approved_change_is_recorded_and_becomes_the_lock(self):
        self.lock("--task", "T01", "--commit", self.tests)
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        code, out, err = self.lock("--task", "T02", "--commit", later, "--reason", "R2 had no negative case",
                                   "--approved-by", "reviewer-agent")
        self.assertEqual(code, 0, out + err)
        saved = self.saved()
        change = saved["changes"][0]
        self.assertEqual((change["file"], change["reason"], change["approved_by"], change["task"]),
                         ("tests/test_export.py", "R2 had no negative case", "reviewer-agent", "T02"))
        self.assertEqual(saved["tasks"]["T01"]["files"]["tests/test_export.py"], change["to"])
        self.assertEqual(self.verify()[0], 0)

    def commit_specs(self, message):
        """Commit the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def test_a_hash_edited_by_hand_is_named_even_after_the_edit_is_committed(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        data = self.saved()
        data["tasks"]["T01"]["files"]["tests/test_export.py"] = hashlib.sha256(b"assert True\n").hexdigest()
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        for committed in (False, True):
            if committed:
                self.commit_specs("001 edited lock")
            code, out, _ = self.verify()
            self.assertEqual(code, 1, out)
            self.assertIn("tests/test_export.py has had another hash in the lock", out)

    def test_an_approved_change_stays_accepted_after_it_is_committed(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        later = self.commit("[001] T02 tests: export again")
        self.lock("--task", "T02", "--commit", later, "--reason", "no negative case", "--approved-by",
                  "engineering-loop:reviewer-agent")
        for committed in (False, True):
            if committed:
                self.commit_specs("001 lock changed")
            code, out, err = self.verify()
            self.assertEqual(code, 0, out + err)

    def test_a_committed_lock_that_is_removed_is_named(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        os.remove(os.path.join(self.spec, "tests-lock.json"))
        code, out, _ = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("was committed in the specs repo and is gone", out)

    def test_a_committed_lock_that_is_emptied_names_what_it_dropped(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.spec, "tests-lock.json", '{"changes": [], "tasks": {}}\n')
        self.commit_specs("001 empty lock")
        code, out, _ = self.verify()
        self.assertEqual(code, 1)
        self.assertIn("T01 no longer locks tests/test_export.py", out)

    def test_a_lock_that_was_never_committed_has_no_history_to_hold_it_to(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.assertEqual(self.verify()[0], 0)

    def edit_by_hand(self, junk=None):
        """Set the lock's hash of the test file to the working file's content, by hand."""
        data = self.saved()
        with open(os.path.join(self.repo, "tests/test_export.py"), "rb") as handle:
            data["tasks"]["T01"]["files"]["tests/test_export.py"] = hashlib.sha256(handle.read()).hexdigest()
        if junk is not None:
            data["changes"] = [{"task": "T01", "file": "x", "from": "0" * 64, "to": "0" * 64, "reason": str(junk),
                                "approved_by": "bob"}]
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")

    def test_the_lock_history_is_read_in_full_not_through_a_window_of_fifty_commits(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        for number in range(52):
            self.edit_by_hand(number)
            self.commit_specs(f"001 edit {number}")
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("tests/test_export.py has had another hash in the lock", out)

    def test_a_spec_folder_renamed_with_git_mv_keeps_its_lock_history_by_spec_number(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        moved = os.path.join(self.project, "001-renamed")
        self.git("mv", self.spec, moved, repo=self.specs)
        self.spec = moved
        self.edit_by_hand()
        self.commit_specs("001 renamed and edited")
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("another hash in the lock", out)

    def test_an_entry_dropped_on_a_branch_that_a_merge_took_the_other_side_of_is_still_named(self):
        self.lock("--task", "T01", "--commit", self.tests)
        self.commit_specs("001 lock")
        self.git("checkout", "-q", "-b", "side", repo=self.specs)
        self.lock("--task", "T02", "--also", "pytest.ini")
        self.commit_specs("001 second task locked on a side branch")
        self.git("checkout", "-q", "main", repo=self.specs)
        write(self.specs, "notes.txt", "main moves on\n")
        self.commit_specs("main moves on")
        self.git("merge", "-q", "-s", "ours", "--no-edit", "side", repo=self.specs)
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("T02 no longer locks pytest.ini", out)

    def test_nothing_to_lock_and_no_lock_to_verify_are_input_errors(self):
        self.assertEqual(self.lock("--task", "T01")[0], 2)
        self.assertEqual(self.verify()[0], 2)
        self.assertEqual(self.lock("--task", "T01", "--also", "missing.py")[0], 2)

    def test_the_old_record_and_check_commands_still_work(self):
        self.assertEqual(run_script("check_tests_locked.py", "check", "--commit", self.tests, "--repo", self.repo)[0], 0)


if __name__ == "__main__":
    unittest.main()
