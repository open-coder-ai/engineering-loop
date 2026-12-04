"""Tests for check_tests_locked.py on a layout-2 split: keys by feature name, one lock per split, history by folder."""
import contextlib
import hashlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
import loop_paths  # noqa: E402


def sha(text):
    """Return the sha256 of a text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def lock_text(task, files, changes=()):
    """Return the text of a tests lock holding one task."""
    return json.dumps({"tasks": {task: {"files": files}}, "changes": list(changes)}, indent=2, sort_keys=True) + "\n"


class SplitCase(RepoCase):
    """A production repo with test files, and a specs repo that holds one project split and one single split."""

    def setUp(self):
        """Write two test files in the production repo and a split of kind project in the specs repo."""
        super().setUp()
        write(self.repo, "tests/test_a.py", "a = 1\n")
        write(self.repo, "tests/test_b.py", "b = 1\n")
        self.commit("tests")
        self.specs, self.project = self.specs_repo()
        write(self.project, ".layout", "specs-layout: 2\n")
        self.split = os.path.join(self.project, "release-1")
        write(self.split, "split.md", "kind: project\n")

    def feature(self, name, split=None):
        """Create a feature folder in a split and return it."""
        folder = os.path.join(split or self.split, name)
        write(folder, "feature.md", f"# Feature: {name}\n")
        return folder

    def lock(self, folder, task, *files, extra=()):
        """Run `lock` for a feature's folder with the given test files; return (exit code, output)."""
        code, out, err = run_script("check_tests_locked.py", "lock", folder, "--task", task, "--also", *files,
                                    *extra, "--repo", self.repo)
        return code, out + err

    def add(self, folder):
        """Run project-add for a feature's folder; return (exit code, output)."""
        code, out, err = run_script("check_tests_locked.py", "project-add", folder)
        return code, out + err

    def project_lock(self):
        """Return the split's own tests lock as read, or None when it has none."""
        path = check_tests_locked.lock_path(self.split)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return check_tests_locked.parse_lock(handle.read())

    def save(self, message="change"):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, "--allow-empty", repo=self.specs)


class WhereTheLockIs(SplitCase):
    """A feature's project lock is the split's, whatever the feature is called."""

    def test_the_project_lock_of_a_feature_is_in_its_split_and_a_layout_1_spec_keeps_its_project_folder(self):
        folder = self.feature("alpha")
        self.assertEqual(check_tests_locked.project_dir_of(folder), self.split)
        spec = os.path.join(self.project, "001-first")
        self.assertEqual(check_tests_locked.project_dir_of(spec), os.path.join(self.project, "project"))

    def test_a_feature_is_an_item_named_by_its_folder_but_one_of_a_single_split_is_a_single_run(self):
        folder = self.feature("alpha")
        self.assertEqual(check_tests_locked.item_of(folder), {"item": "alpha", "feature": "alpha"})
        write(self.project, "solo/split.md", "kind: single\n")
        self.assertIsNone(check_tests_locked.item_of(self.feature("alpha", os.path.join(self.project, "solo"))))

    def test_a_split_whose_kind_cannot_be_read_stops_instead_of_being_guessed(self):
        write(self.project, "odd/split.md", "no kind here\n")
        folder = self.feature("alpha", os.path.join(self.project, "odd"))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            check_tests_locked.item_of(folder)

    def test_a_folder_in_a_split_with_a_name_no_feature_has_is_refused(self):
        folder = self.feature("Bad_Name")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            check_tests_locked.item_of(folder)

    def test_a_folder_that_holds_split_md_inside_a_split_is_refused_not_guessed(self):
        folder = self.feature("alpha")
        write(folder, "split.md", "kind: project\n")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            check_tests_locked.project_dir_of(folder)

    def test_the_repair_item_of_a_split_is_an_item(self):
        folder = os.path.join(self.split, "repair-1")
        os.makedirs(folder)
        self.assertEqual(check_tests_locked.item_of(folder)["item"], "repair-1")


class TwoFeaturesOneSplit(SplitCase):
    """Two features of one split add to one project lock without a key or an entry in common."""

    def test_each_feature_adds_its_own_keys_to_the_split_lock(self):
        alpha, beta = self.feature("alpha"), self.feature("beta")
        self.assertEqual(self.lock(alpha, "T01", "tests/test_a.py")[0], 0)
        self.assertEqual(self.lock(beta, "T01", "tests/test_b.py")[0], 0)
        self.assertEqual(self.add(alpha)[0], 0)
        self.assertEqual(self.add(beta)[0], 0)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["alpha:T01", "beta:T01"])
        self.assertEqual(check_tests_locked.locked_files(self.project_lock()),
                         {"tests/test_a.py": sha("a = 1\n"), "tests/test_b.py": sha("b = 1\n")})

    def test_features_named_with_a_leading_number_keep_separate_keys(self):
        first, second = self.feature("2-factor"), self.feature("2-sso")
        self.lock(first, "T01", "tests/test_a.py")
        self.lock(second, "T01", "tests/test_b.py")
        self.add(first)
        self.add(second)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["2-factor:T01", "2-sso:T01"])

    def test_a_feature_locking_a_file_another_feature_locked_with_other_content_is_refused(self):
        alpha, beta = self.feature("alpha"), self.feature("beta")
        self.lock(alpha, "T01", "tests/test_a.py")
        self.add(alpha)
        write(self.repo, "tests/test_a.py", "a = 2\n")
        code, out = self.lock(beta, "T01", "tests/test_a.py")
        self.assertEqual(code, 1, out)
        self.assertIn("already locked with other content", out)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["alpha:T01"])

    def test_the_second_split_has_a_lock_of_its_own(self):
        other = os.path.join(self.project, "release-2")
        write(other, "split.md", "kind: project\n")
        alpha, gamma = self.feature("alpha"), self.feature("gamma", other)
        self.lock(alpha, "T01", "tests/test_a.py")
        self.lock(gamma, "T01", "tests/test_b.py")
        self.add(alpha)
        self.add(gamma)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["alpha:T01"])
        self.assertTrue(os.path.exists(check_tests_locked.lock_path(other)))

    def test_project_add_takes_the_record_lock_of_the_project_folder_around_the_write(self):
        alpha = self.feature("alpha")
        self.lock(alpha, "T01", "tests/test_a.py")
        seen = []

        @contextlib.contextmanager
        def held(folder, what):
            """Record that the lock was taken before the split lock existed, and where."""
            seen.append((folder, os.path.exists(check_tests_locked.lock_path(self.split))))
            yield

        args = mock.Mock(spec_dir=alpha)
        with mock.patch.object(loop_paths, "exclusive", held), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check_tests_locked.project_add(args), 0)
        self.assertEqual(seen, [(self.project, False)])
        self.assertTrue(os.path.exists(check_tests_locked.lock_path(self.split)))

    def test_project_sync_adds_every_merged_feature_of_the_split(self):
        alpha, beta = self.feature("alpha"), self.feature("beta")
        self.lock(alpha, "T01", "tests/test_a.py")
        self.lock(beta, "T01", "tests/test_b.py")
        write(self.split, "status.json", json.dumps({"items": {
            "alpha": {"state": "merged", "spec": "alpha"}, "beta": {"state": "failed", "spec": "beta"}}}))
        code, out, _ = run_script("check_tests_locked.py", "project-sync", self.split)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.project_lock()["tasks"]), ["alpha:T01"])


class VerifyLock(SplitCase):
    """verify-lock judges the split's project lock for a feature, as it does the project lock of a layout-1 item."""

    def setUp(self):
        """Lock a test of alpha in the project lock, and a test of beta in beta's own lock."""
        super().setUp()
        self.alpha, self.beta = self.feature("alpha"), self.feature("beta")
        self.lock(self.alpha, "T01", "tests/test_a.py")
        self.add(self.alpha)
        self.lock(self.beta, "T01", "tests/test_b.py")

    def verify(self, folder, *extra):
        """Run verify-lock for a folder; return (exit code, output)."""
        code, out, err = run_script("check_tests_locked.py", "verify-lock", folder, "--repo", self.repo, *extra)
        return code, out + err

    def test_untouched_tests_pass_with_the_project_lock_counted(self):
        code, out = self.verify(self.beta)
        self.assertEqual(code, 0, out)
        self.assertIn("1 project-locked file(s) unchanged", out)

    def test_an_edit_of_a_test_another_feature_locked_is_found_for_this_feature(self):
        write(self.repo, "tests/test_a.py", "a = 99\n")
        code, out = self.verify(self.beta)
        self.assertEqual(code, 1, out)
        self.assertIn("PROJECT LOCK CHANGED", out)
        self.assertIn("tests/test_a.py differs from the project tests lock", out)

    def test_a_feature_that_merged_with_its_tests_missing_from_the_project_lock_is_found(self):
        self.save()
        write(self.split, "status.json", json.dumps({"items": {"alpha": {"state": "merged", "spec": "alpha"},
                                                              "beta": {"state": "merged", "spec": "beta"}}}))
        head = self.git("rev-parse", "HEAD")
        found = check_tests_locked.unlocked_merged_items(self.repo, self.split, head, "alpha")
        self.assertEqual(found, ["beta (beta) is merged but its tests are not in the project lock: run project-add beta"])
        self.assertEqual(check_tests_locked.unlocked_merged_items(self.repo, self.split, head, "beta"), [])

    def test_an_approved_correction_in_a_feature_lock_lets_the_project_lock_follow(self):
        write(self.split, "tests-lock.json", lock_text("alpha:T01", {"tests/test_a.py": sha("a = 1\n")}))
        first, second = sha("a = 1\n"), sha("a = 2\n")
        write(self.repo, "tests/test_a.py", "a = 2\n")
        change = {"task": "T01", "file": "tests/test_a.py", "from": first, "to": second,
                  "reason": "the rule moved", "approved_by": "reviewer-agent"}
        write(self.beta, "tests-lock.json", lock_text("T01", {"tests/test_a.py": second}, [change]))
        self.assertEqual(check_tests_locked.project_lock_problems(self.repo, self.split), [])
        other = os.path.join(self.project, "release-2")  # a correction another split approved is not this split's
        write(other, "split.md", "kind: project\n")
        third = sha("a = 3\n")
        elsewhere = {**change, "to": third, "reason": "elsewhere"}
        write(self.feature("gamma", other), "tests-lock.json", lock_text("T01", {"tests/test_a.py": third}, [elsewhere]))
        write(self.repo, "tests/test_a.py", "a = 3\n")
        self.assertEqual(len(check_tests_locked.project_lock_problems(self.repo, self.split)), 1)

    def test_the_same_edit_without_an_approved_correction_is_found(self):
        write(self.repo, "tests/test_a.py", "a = 2\n")
        found = check_tests_locked.project_lock_problems(self.repo, self.split)
        self.assertEqual(len(found), 1)
        self.assertIn("no approved correction records the change", found[0])


class HistoryByFolder(SplitCase):
    """The committed history of a lock is read per folder: no number, no bare name stands for another folder."""

    def test_features_numbered_alike_do_not_share_a_lock_history(self):
        first, second = self.feature("2-factor"), self.feature("2-sso")
        write(first, "tests-lock.json", lock_text("T01", {"tests/test_a.py": sha("a = 1\n")}))
        write(second, "tests-lock.json", lock_text("T01", {"tests/test_b.py": sha("b = 1\n")}))
        self.save()
        self.assertEqual(check_tests_locked.dropped_from_lock(first), [])
        self.assertEqual(check_tests_locked.dropped_from_lock(second), [])

    def test_a_dropped_entry_is_still_found_for_the_feature_that_lost_it(self):
        first, second = self.feature("2-factor"), self.feature("2-sso")
        write(first, "tests-lock.json", lock_text("T01", {"tests/test_a.py": sha("a = 1\n")}))
        write(second, "tests-lock.json", lock_text("T01", {"tests/test_b.py": sha("b = 1\n")}))
        self.save()
        write(first, "tests-lock.json", lock_text("T02", {"tests/test_a.py": sha("a = 1\n")}))
        found = check_tests_locked.dropped_from_lock(first)
        self.assertEqual(found, ["T01 no longer locks tests/test_a.py"])
        self.assertEqual(check_tests_locked.dropped_from_lock(second), [])

    def test_a_relative_path_reads_the_same_history_as_the_absolute_one_from_any_directory(self):
        folder = self.feature("alpha")
        write(folder, "tests-lock.json", lock_text("T01", {"tests/test_a.py": sha("a = 1\n")}))
        self.save()
        write(folder, "tests-lock.json", lock_text("T02", {"tests/test_a.py": sha("a = 1\n")}))
        want = ["T01 no longer locks tests/test_a.py"]
        self.assertEqual(check_tests_locked.dropped_from_lock(folder), want)
        for cwd, spec in ((self.project, "release-1/alpha"), (self.project, "./release-1/alpha"),
                          (self.split, "alpha"), (self.split, "./alpha"), (folder, ".")):
            old = os.getcwd()
            os.chdir(cwd)
            try:
                self.assertEqual(check_tests_locked.dropped_from_lock(spec), want, (cwd, spec))
            finally:
                os.chdir(old)

    def test_a_folder_in_a_split_that_is_no_feature_and_no_repair_refuses_the_correction_scan(self):
        os.makedirs(os.path.join(self.split, "Stray_Dir"))
        os.makedirs(os.path.join(self.split, "design"))  # a split's own documents folder is not a feature
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            check_tests_locked.spec_names(self.split)

    def test_a_split_and_a_feature_with_one_name_keep_their_own_histories(self):
        nested = os.path.join(self.split, "release-1")
        write(nested, "feature.md", "# Feature: release-1\n")
        write(nested, "tests-lock.json", lock_text("T01", {"tests/test_b.py": sha("b = 1\n")}))
        write(self.split, "tests-lock.json", lock_text("release-1:T01", {"tests/test_a.py": sha("a = 1\n")}))
        self.save()
        self.assertEqual(check_tests_locked.dropped_from_lock(self.split), [])
        self.assertEqual(check_tests_locked.dropped_from_lock(nested), [])

    def test_an_unreadable_old_lock_is_found_for_its_feature_and_not_for_another(self):
        first, second = self.feature("2-a"), self.feature("2-b")
        write(first, "tests-lock.json", "not a lock\n")
        write(second, "tests-lock.json", lock_text("T01", {"tests/test_b.py": sha("b = 1\n")}))
        self.save()
        write(first, "tests-lock.json", lock_text("T01", {"tests/test_a.py": sha("a = 1\n")}))
        self.assertIn(check_tests_locked.LOCK_UNREADABLE, check_tests_locked.dropped_from_lock(first))
        self.assertNotIn(check_tests_locked.LOCK_UNREADABLE, check_tests_locked.dropped_from_lock(second))


if __name__ == "__main__":
    unittest.main()
