"""Tests for the one strict tests-lock schema and the regular-file rule, in the local gate."""
import hashlib
import json
import os
import tempfile

from helpers import RepoCase, SYMLINKS, bad_locks, run_script, write
from seal_helpers import approve_for

TEST = "tests/test_export.py"
BODY = "assert export() == 1\n"
UNREADABLE = "lock history holds a version that cannot be read"
NOT_FILE = "is no longer a regular file"


class LockCase(RepoCase):
    """A production repo with one committed test, a specs repo, and a spec folder whose lock holds that test."""

    def setUp(self):
        """Commit the test, create the specs repo and lock the test in the spec folder."""
        super().setUp()
        write(self.repo, TEST, BODY)
        self.tests = self.commit("tests")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        os.makedirs(self.spec)
        self.lock_file = os.path.join(self.spec, "tests-lock.json")
        self.sha = hashlib.sha256(BODY.encode()).hexdigest()
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--also", TEST,
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        with open(self.lock_file, encoding="utf-8") as handle:
            self.valid = handle.read()

    def save(self, message):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def verify(self, *extra):
        """Run verify-lock for the spec folder; return (exit code, stdout, stderr)."""
        return run_script("check_tests_locked.py", "verify-lock", self.spec, "--repo", self.repo, *extra)


class ChainedChanges(LockCase):
    """A lock's changes form a chain: each starts from the hash the file had, and the last ends at the one held."""

    def change(self, body, reason="the test was wrong", approver="reviewer-agent"):
        """Rewrite the test and lock it again with an approved change; return the exit code and output."""
        write(self.repo, TEST, body)
        self.commit("edit the test")
        approve_for(self, self.spec, self.repo, ["--approved-by", approver])
        return run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--also", TEST, "--repo",
                          self.repo, "--reason", reason, "--approved-by", approver)

    def test_two_approved_changes_in_a_row_form_a_chain_and_verify(self):
        self.save("lock")
        self.assertEqual(self.change("assert export() == 2\n")[0], 0)
        self.assertEqual(self.change("assert export() == 3\n")[0], 0)
        with open(self.lock_file, encoding="utf-8") as handle:
            changes = json.load(handle)["changes"]
        self.assertEqual(changes[1]["from"], changes[0]["to"])
        self.assertEqual(changes[0]["from"], self.sha)
        self.assertEqual(self.verify()[0], 0)

    def test_a_change_that_does_not_start_from_the_hash_the_file_had_is_not_a_lock(self):
        self.assertEqual(self.change("assert export() == 2\n")[0], 0)
        self.assertEqual(self.change("assert export() == 3\n")[0], 0)
        with open(self.lock_file, encoding="utf-8") as handle:
            data = json.load(handle)
        data["changes"][1]["from"] = "0" * 64
        write(self.spec, "tests-lock.json", json.dumps(data))
        code, _, err = self.verify()
        self.assertEqual((code, "not a tests lock" in err), (2, True), err)

    def test_a_chain_that_does_not_end_at_the_hash_held_now_is_not_a_lock(self):
        self.assertEqual(self.change("assert export() == 2\n")[0], 0)
        with open(self.lock_file, encoding="utf-8") as handle:
            data = json.load(handle)
        data["tasks"]["T01"]["files"][TEST] = self.sha
        write(self.spec, "tests-lock.json", json.dumps(data))
        self.assertEqual(self.verify()[0], 2)

    def test_a_change_whose_first_from_is_not_the_first_committed_hash_is_refused_in_the_history(self):
        self.save("lock")
        self.assertEqual(self.change("assert export() == 2\n")[0], 0)
        with open(self.lock_file, encoding="utf-8") as handle:
            data = json.load(handle)
        data["changes"][0]["from"] = "1" * 64
        write(self.spec, "tests-lock.json", json.dumps(data))
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("starts from a hash the lock never held first", out)

    def test_the_ordinary_lock_and_one_approved_change_stay_silent(self):
        self.save("lock")
        self.assertEqual(self.change("assert export() == 2\n")[0], 0)
        code, out, err = self.verify()
        self.assertEqual(code, 0, out + err)


class StrictSchema(LockCase):
    """One schema: a lock that is not exactly what 'lock' writes is refused, wherever it is read."""

    def test_the_lock_the_script_writes_is_valid(self):
        self.assertEqual(self.verify()[0], 0)

    def test_a_current_lock_outside_the_schema_cannot_be_checked(self):
        for name, text in bad_locks(TEST, self.sha).items():
            write(self.spec, "tests-lock.json", text)
            code, out, err = self.verify()
            self.assertEqual((code, "not a tests lock" in err), (2, True), (name, out, err))

    def test_a_historical_lock_outside_the_schema_is_never_skipped_it_is_refused(self):
        for name, text in bad_locks(TEST, self.sha).items():
            write(self.spec, "tests-lock.json", text)
            self.save(f"lock as {name}")
            write(self.spec, "tests-lock.json", self.valid)
            self.save(f"lock restored after {name}")
            code, out, err = self.verify()
            self.assertEqual((code, UNREADABLE in out), (1, True), (name, out, err))
            self.git("reset", "-q", "--hard", "HEAD~2", repo=self.specs)

    def test_the_pair_form_that_hid_a_weakened_test_is_refused(self):
        write(self.spec, "tests-lock.json", bad_locks(TEST, self.sha)["tasks as pairs"])
        self.save("lock as pairs")
        write(self.repo, TEST, "assert True\n")
        weak = self.commit("weaken the test")
        write(self.spec, "tests-lock.json", self.valid.replace(self.sha, hashlib.sha256(b"assert True\n").hexdigest()))
        code, out, err = self.verify("--head", weak)
        self.assertEqual((code, UNREADABLE in out), (1, True), out + err)

    def test_a_lock_nested_a_hundred_thousand_deep_is_invalid_not_a_crash(self):
        write(self.spec, "tests-lock.json", "[" * 100000)
        code, out, err = self.verify()
        self.assertEqual((code, "Traceback" in err, "not a tests lock" in err), (2, False, True), err[-300:])
        self.save("a deep lock")
        write(self.spec, "tests-lock.json", self.valid)
        self.save("restored")
        code, out, err = self.verify()
        self.assertEqual((code, "Traceback" in err, UNREADABLE in out), (1, False, True), err[-300:])

    def test_a_path_the_schema_refuses_is_never_written_into_a_lock(self):
        write(self.repo, "tests/a\\b.py", BODY)
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T02", "--also",
                                    "tests/a\\b.py", "--repo", self.repo)
        self.assertEqual(code, 2, out + err)


class RegularFile(LockCase):
    """A locked path must be a regular file blob at the judged commit and in the working tree."""

    def expect_refused(self, *extra):
        """Assert verify-lock names the test as no longer a regular file."""
        code, out, err = self.verify(*extra)
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"{TEST} {NOT_FILE}", out)

    def replace_with_symlink(self):
        """Replace the test by a symlink whose target text equals the old content; return nothing."""
        os.remove(os.path.join(self.repo, TEST))
        os.symlink(BODY, os.path.join(self.repo, TEST))

    @SYMLINKS
    def test_a_symlink_whose_target_text_is_the_old_content_is_refused_at_a_commit(self):
        self.replace_with_symlink()
        head = self.commit("symlink")
        self.assertEqual(self.git("ls-tree", head, "--", TEST).split()[0], "120000")
        self.expect_refused("--head", head)

    @SYMLINKS
    def test_a_symlink_to_a_file_with_the_old_content_is_refused_in_the_working_tree(self):
        write(self.repo, "real.py", BODY)
        os.remove(os.path.join(self.repo, TEST))
        os.symlink(os.path.join(self.repo, "real.py"), os.path.join(self.repo, TEST))
        self.expect_refused()

    def test_a_submodule_entry_is_refused_at_a_commit(self):
        self.git("rm", "-q", "-f", TEST)
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.base},{TEST}")
        self.git("commit", "-q", "-m", "submodule")
        self.expect_refused("--head", self.git("rev-parse", "HEAD"))

    def test_a_directory_is_refused_at_a_commit_and_in_the_working_tree(self):
        os.remove(os.path.join(self.repo, TEST))
        write(self.repo, f"{TEST}/inner.py", BODY)
        self.expect_refused()
        self.expect_refused("--head", self.commit("directory"))

    def test_a_missing_path_is_refused_at_a_commit_and_in_the_working_tree(self):
        os.remove(os.path.join(self.repo, TEST))
        self.expect_refused()
        self.expect_refused("--head", self.commit("deleted"))

    @SYMLINKS
    def test_a_parent_folder_that_became_a_symlink_is_refused_in_the_working_tree(self):
        os.rename(os.path.join(self.repo, "tests"), os.path.join(self.repo, "moved"))
        os.symlink(os.path.join(self.repo, "moved"), os.path.join(self.repo, "tests"))
        self.expect_refused()

    def test_an_exec_bit_alone_is_not_a_difference_at_a_commit_or_in_the_working_tree(self):
        self.git("update-index", "--chmod=+x", TEST)
        code, out, err = self.verify()
        self.assertEqual(code, 0, out + err)
        self.git("commit", "-q", "-m", "make it executable")
        head = self.git("rev-parse", "HEAD")
        self.assertEqual(self.git("ls-tree", head, "--", TEST).split()[0], "100755")
        code, out, err = self.verify("--head", head)
        self.assertEqual(code, 0, out + err)

    @SYMLINKS
    def test_a_path_that_is_not_a_regular_file_is_never_locked(self):
        write(self.repo, "real.py", BODY)
        os.symlink("real.py", os.path.join(self.repo, "link.py"))
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T02", "--also", "link.py",
                                    "--repo", self.repo)
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("not a regular file", out + err)
        head = self.commit("a symlink in a tests commit")
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T02", "--commit", head,
                                    "--repo", self.repo)
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("not a regular file", out + err)
        with open(self.lock_file, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), self.valid)


class LoopGateRefusals(LockCase):
    """The local gate reads the lock with the same schema."""

    def setUp(self):
        """Put the production repo on a loop branch and point the gate at the specs repo."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        write(self.spec, "spec.md", "# Spec 001: Export\n")
        self.save("spec and lock")

    def gate(self, event="commit"):
        """Run the gate for an event; return (exit code, stdout, stderr)."""
        return run_script("loop_gate.py", "check", event, "--repo", self.repo, env=self.env)

    def test_a_pair_form_current_lock_cannot_be_checked(self):
        write(self.spec, "tests-lock.json", bad_locks(TEST, self.sha)["tasks as pairs"])
        code, out, err = self.gate()
        self.assertEqual((code, "not a tests lock" in err), (2, True), out + err)

    def test_a_pair_form_historical_lock_is_refused_with_the_same_words(self):
        write(self.spec, "tests-lock.json", bad_locks(TEST, self.sha)["tasks as pairs"])
        self.save("lock as pairs")
        write(self.spec, "tests-lock.json", self.valid)
        self.save("lock restored")
        code, out, err = self.gate()
        self.assertEqual((code, UNREADABLE in out), (1, True), out + err)
        self.assertEqual(json.loads(self.valid)["tasks"]["T01"]["files"][TEST], self.sha)
