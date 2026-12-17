"""Folder mode in the spec, plan and build scripts: the change set between snapshots, the live folder, and progress."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import RepoCase, SCRIPTS, person_only, review_plan, run_script, write
from test_check_coverage import PLAN as COVERAGE_PLAN
from test_check_coverage import SPEC as COVERAGE_SPEC
from test_check_coverage import TASKS as COVERAGE_TASKS

sys.path.insert(0, SCRIPTS)
import folder_backend
import loop_folder

PLAN = """# Plan 001: Export

## Tasks
### T01: refactor rows
- Sizing: files [1: src/rows.py] · module [src] · public interface [no] · data or migration [no] · config or CI [no] → [small]
"""


def slurp(path, mode="r"):
    """Return a whole file's text (mode "r") or bytes (mode "rb")."""
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as handle:
        return handle.read()


class Folder(unittest.TestCase):
    """A plain project folder in folder mode, with a state folder and a loop home outside it."""

    def setUp(self):
        """Choose folder mode on a folder with src/rows.py and a spec folder."""
        self.tmp = tempfile.mkdtemp(prefix="el-fscripts-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.realpath(os.path.join(self.tmp, "work"))
        self.state = os.path.join(self.tmp, "state")
        self.specs_folder = os.path.join(self.tmp, "loop-specs")
        os.makedirs(self.specs_folder)
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "home")}
        self.spec = os.path.join(self.tmp, "specs", "001-export")
        write(self.folder, "src/rows.py", "rows = []\n")
        write(self.spec, "plan.md", PLAN)
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--state", self.state,
                                    "--specs-folder", self.specs_folder,
                                    env=self.env)
        self.assertEqual((code, err), (0, ""), out)
        self.snapshot()

    def snapshot(self):
        """Take a snapshot of the folder; return the number it was given."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder)
        self.assertEqual(code, 0, err)
        return int(re.match(r"snapshot (\d+)", out).group(1))

    def script(self, name, *args):
        """Run a script from inside the folder with the temporary loop home; return (exit code, stdout, stderr)."""
        return run_script(name, *args, cwd=self.folder, env=self.env)

    def diff(self, *args):
        """Run select_checks.py diff on the folder."""
        return self.script("select_checks.py", "diff", "--repo", self.folder, *args)

    def one_line_refusal(self, result, *words):
        """Assert a script exited 2 with one error line holding words and no traceback."""
        code, out, err = result
        self.assertEqual(code, 2, out + err)
        text = (out + err).strip()
        self.assertEqual(len(text.splitlines()), 1, text)
        self.assertNotIn("Traceback", text)
        for word in words:
            self.assertIn(word, text)


class ChangeSet(Folder):
    """select_checks.py diff and check_sizing.py read the change set from snapshots, not from git."""

    @person_only
    def test_a_path_added_between_two_snapshots_selects_its_area(self):
        write(self.folder, "auth/login.py", "x = 1\n")
        self.snapshot()
        code, out, err = self.diff("--base", "1", "--head", "2")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("security", out)
        self.assertIn("changed file auth/login.py", out)

    @person_only
    def test_an_unchanged_folder_selects_nothing(self):
        self.snapshot()
        code, out, _ = self.diff("--base", "1", "--head", "2")
        self.assertEqual(code, 0, out)
        self.assertNotIn("changed file", out)

    @person_only
    def test_a_signal_in_an_added_line_is_read_from_the_stored_copy_not_the_live_file(self):
        write(self.folder, "src/rows.py", "rows = []\npassword = 'x'\n")
        self.snapshot()
        write(self.folder, "src/rows.py", "rows = []\n")  # put back after the snapshot
        code, out, _ = self.diff("--base", "1", "--head", "2")
        self.assertEqual(code, 0, out)
        self.assertIn("security", out)
        self.assertIn("src/rows.py adds: password = 'x'", out)

    @person_only
    def test_no_head_compares_the_live_folder_without_storing_anything(self):
        write(self.folder, "src/rows.py", "rows = []\napi_key = 'x'\n")
        before = slurp(os.path.join(self.state, "log.jsonl"), "rb")
        code, out, _ = self.diff("--base", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("src/rows.py adds: api_key = 'x'", out)
        self.assertEqual(slurp(os.path.join(self.state, "log.jsonl"), "rb"), before)

    @person_only
    def test_a_removed_line_is_seen_as_removed(self):
        write(self.folder, "src/rows.py", "rows = []\npassword = 'x'\n")
        self.snapshot()
        write(self.folder, "src/rows.py", "rows = []\n")
        self.snapshot()
        code, out, _ = self.diff("--base", "2", "--head", "3")
        self.assertIn("src/rows.py removes: password = 'x'", out)
        self.assertEqual(code, 0, out)

    @person_only
    def test_with_a_plan_the_dependency_check_cannot_run_so_the_exit_is_2_even_when_nothing_is_undeclared(self):
        write(self.folder, "package.json", '{"dependencies": {"left-pad": "1.0.0"}}\n')
        self.snapshot()
        code, out, _ = self.diff("--base", "1", "--head", "2", "--plan", os.path.join(self.spec, "plan.md"),
                                 "--task", "T01")
        self.assertEqual(code, 2, out)
        self.assertIn("dependency check CANNOT CHECK", out)
        self.assertIn("folder mode", out)

    @person_only
    def test_an_undeclared_area_is_still_listed_when_the_dependency_check_cannot_run(self):
        write(self.folder, "auth/login.py", "x = 1\n")
        self.snapshot()
        code, out, _ = self.diff("--base", "1", "--head", "2", "--plan", os.path.join(self.spec, "plan.md"),
                                 "--task", "T01")
        self.assertEqual(code, 2, out)
        self.assertIn("UNDECLARED by the plan for T01: security", out)
        self.assertIn("dependency check CANNOT CHECK", out)

    @person_only
    def test_without_a_plan_the_diff_still_exits_0(self):
        write(self.folder, "package.json", '{"dependencies": {"left-pad": "1.0.0"}}\n')
        self.snapshot()
        self.assertEqual(self.diff("--base", "1", "--head", "2")[0], 0)

    @person_only
    def test_the_sizing_check_counts_the_files_between_snapshots(self):
        write(self.folder, "src/rows.py", "rows = [1]\n")
        write(self.folder, "src/extra.py", "x = 1\n")
        self.snapshot()
        code, out, err = self.script("check_sizing.py", os.path.join(self.spec, "plan.md"), "T01", "--base", "1",
                                     "--head", "2", "--repo", self.folder)
        self.assertEqual(code, 0, out + err)
        self.assertIn("declared 1, actual 2", out)
        self.assertIn("src/extra.py", out)

    @person_only
    def test_a_missing_snapshot_is_one_cannot_check_line(self):
        self.one_line_refusal(self.diff("--base", "1", "--head", "9"), "cannot check", "no snapshot 9")

    @person_only
    def test_a_missing_store_is_one_cannot_check_line(self):
        shutil.rmtree(self.state)
        self.one_line_refusal(self.diff("--base", "1"), "cannot check", "no snapshot log")

    @person_only
    def test_a_tampered_log_is_one_cannot_check_line(self):
        path = os.path.join(self.state, "log.jsonl")
        text = slurp(path).replace('"n":1', '"n":2')
        write(os.path.dirname(path), os.path.basename(path), text)
        self.one_line_refusal(self.diff("--base", "1"), "cannot check", "altered")

    @person_only
    def test_a_changed_binary_file_assumes_the_content_signals(self):
        with open(os.path.join(self.folder, "blob.bin"), "wb") as out:
            out.write(b"\0\1")
        self.snapshot()
        with open(os.path.join(self.folder, "blob.bin"), "wb") as out:
            out.write(b"\0\2")
        self.snapshot()
        code, out, _ = self.diff("--base", "2", "--head", "3")
        self.assertEqual(code, 0, out)
        self.assertIn("not read, so its content signals are assumed", out)

    @person_only
    def test_an_unreadable_file_is_changed_and_its_signals_are_assumed(self):
        with mock.patch.object(folder_backend, "scan", return_value=({}, 0, ["secret.txt"])), \
                mock.patch.object(loop_folder, "mode", return_value=(self.folder, self.state)):
            unread = []
            loop_folder.diff_text(self.folder, "1", None, unread)
            files = loop_folder.changed_files(self.folder, "1", None)
        self.assertIn(("secret.txt", loop_folder.UNREAD_NOTE), unread)
        self.assertIn("secret.txt", files)


class Plan(Folder):
    """check_coverage.py and check_task.py in folder mode."""

    @person_only
    def test_the_plan_stage_runs_in_a_folder_with_no_git(self):
        specs = os.path.join(self.tmp, "specs2")
        write(specs, "spec.md", COVERAGE_SPEC)
        title, rest = COVERAGE_PLAN.split("\n", 1)
        write(specs, "plan.md", title + "\n\n## How it works today\n- `src/rows.py` writes rows\n" + rest
              + COVERAGE_TASKS)
        review_plan(specs)
        code, out, err = self.script("check_coverage.py", specs, "--stage", "plan", "--repo", self.folder)
        self.assertEqual((code, err), (0, ""), out)

    @person_only
    def test_the_verify_stage_says_the_record_is_not_checked_in_folder_mode(self):
        self.one_line_refusal(self.script("check_coverage.py", self.spec, "--repo", self.folder), "folder mode",
                              "was not checked")

    @person_only
    def test_check_task_reports_each_check_and_names_the_one_it_cannot_make(self):
        write(self.folder, "auth/login.py", "x = 1\n")
        self.snapshot()
        code, out, _ = self.script("check_task.py", self.spec, "--task", "T01", "--base", "1", "--head", "2",
                                   "--repo", self.folder)
        self.assertEqual(code, 2, out)
        self.assertIn("select_checks: error", out)
        self.assertNotIn("select_checks: fail", out)
        self.assertIn("UNDECLARED by the plan for T01: security", out)
        self.assertIn("dependency check CANNOT CHECK", out)
        self.assertIn("tool-configs: error", out)
        self.assertIn("folder mode", out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("git diff", out.split("tool-configs")[1])


class LockedTask(Folder):
    """check_task.py in folder mode with a tests lock: its lock check goes through the lock check's --folder form."""

    def setUp(self):
        """Lock tests/test_rows.py for T01 in a spec folder inside the folder, and keep the anchor."""
        super().setUp()
        self.spec = os.path.join(self.folder, "specs", "001-export")
        write(self.spec, "plan.md", PLAN)
        write(self.folder, "tests/test_rows.py", "assert 1\n")
        code, out, err = self.script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--folder",
                                     self.folder, "--also", "tests/test_rows.py")
        self.assertEqual((code, err), (0, ""), out)
        write(self.folder, "src/rows.py", "rows = [1]\n")
        self.build = self.snapshot()
        self.anchor = run_script("folder_backend.py", "--state", self.state, "head")[1].strip()

    def check(self, *extra):
        """Run check_task.py for T01 against the build snapshot; return (exit code, stdout, stderr)."""
        return self.script("check_task.py", self.spec, "--task", "T01", "--base", "1", "--head", str(self.build),
                           "--repo", self.folder, *extra)

    def lock_line(self, out):
        """Return the verify-lock line and its indented lines of the output."""
        return out.split("sizing:")[0]

    @person_only
    def test_an_unchanged_lock_passes_with_the_snapshot_and_the_anchor(self):
        code, out, err = self.check("--anchor", self.anchor)
        self.assertIn("verify-lock: tests locked: pass", out + err)
        self.assertNotIn("verify-lock: fail", out)
        self.assertNotIn("Traceback", out + err)

    @person_only
    def test_a_lock_edited_after_locking_fails(self):
        write(self.folder, "tests/test_rows.py", "assert 2\n")
        code, out, _ = self.check("--anchor", self.anchor)
        self.assertEqual(code, 2, out)  # the lock check's own exit is 1; the folder-mode checks that cannot run make 2
        self.assertIn("verify-lock: fail (exit 1)", out)
        self.assertIn("tests/test_rows.py", self.lock_line(out))

    @person_only
    def test_a_locked_test_edited_in_the_snapshot_but_restored_live_is_not_ok(self):
        write(self.folder, "tests/test_rows.py", "assert 2\n")
        edited = self.snapshot()
        write(self.folder, "tests/test_rows.py", "assert 1\n")
        self.build = edited
        code, out, _ = self.check("--anchor", self.anchor)
        self.assertEqual(code, 2, out)
        self.assertIn("verify-lock: fail (exit 1)", out)
        self.assertIn("- tests/test_rows.py", self.lock_line(out))
        self.assertNotIn("tests locked: pass", out)

    def edited_in_snapshot(self, change):
        """Apply change() to the folder, snapshot it as the build, then put tests/test_rows.py back as locked."""
        change()
        self.build = self.snapshot()
        write(self.folder, "tests/test_rows.py", "assert 1\n")
        for extra in ("tests/test_rows2.py",):
            path = os.path.join(self.folder, extra)
            if os.path.exists(path):
                os.remove(path)

    def failed_naming(self, name):
        """Run the check with the anchor; assert the lock line FAILED, names the file, and is not ok."""
        code, out, _ = self.check("--anchor", self.anchor)
        self.assertEqual(code, 2, out)
        self.assertIn("verify-lock: fail (exit 1)", out)
        self.assertIn(f"- {name}", self.lock_line(out))
        self.assertNotIn("verify-lock: tests locked: pass", out)

    @person_only
    def test_a_locked_test_deleted_in_the_snapshot_fails(self):
        self.edited_in_snapshot(lambda: os.remove(os.path.join(self.folder, "tests", "test_rows.py")))
        self.failed_naming("tests/test_rows.py")

    @person_only
    def test_a_locked_test_renamed_in_the_snapshot_fails(self):
        self.edited_in_snapshot(lambda: os.rename(os.path.join(self.folder, "tests", "test_rows.py"),
                                                  os.path.join(self.folder, "tests", "test_rows2.py")))
        self.failed_naming("tests/test_rows.py")

    @person_only
    def test_a_lock_path_the_snapshot_manifest_lacks_fails(self):
        write(self.folder, "tests/test_extra.py", "assert 3\n")
        code, out, err = self.script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--folder",
                                     self.folder, "--also", "tests/test_extra.py")
        self.assertEqual((code, err), (0, ""), out)
        self.anchor = run_script("folder_backend.py", "--state", self.state, "head")[1].strip()
        self.failed_naming("tests/test_extra.py")

    @person_only
    def test_a_corrupt_manifest_is_could_not_check(self):
        manifests = os.path.join(self.state, "manifests")
        for name in os.listdir(manifests):
            with open(os.path.join(manifests, name), "w", encoding="utf-8") as out:
                out.write("{}")
        code, out, _ = self.check("--anchor", self.anchor)
        self.assertEqual(code, 2, out)
        self.assertIn("verify-lock: error (exit 2)", out)
        self.assertNotIn("verify-lock: tests locked: pass", out)

    @person_only
    def test_a_head_naming_a_missing_snapshot_is_could_not_check(self):
        self.build = 99
        code, out, _ = self.check("--anchor", self.anchor)
        self.assertEqual(code, 2, out)
        self.assertIn("verify-lock: error (exit 2)", out)
        self.assertNotIn("verify-lock: tests locked: pass", out)

    @person_only
    def test_an_unchanged_snapshot_reports_the_lock_ok_in_that_snapshot(self):
        code, out, err = self.check("--anchor", self.anchor)
        self.assertIn(f"verify-lock: tests locked: pass (1 locked file(s) unchanged in snapshot {self.build})", out,
                      out + err)

    @person_only
    def test_no_anchor_is_could_not_check_never_ok(self):
        code, out, _ = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("verify-lock: error (exit 2)", out)
        self.assertIn("anchor", self.lock_line(out))
        self.assertNotIn("verify-lock: tests locked: pass", out)

    @person_only
    def test_a_wrong_anchor_is_could_not_check_never_ok(self):
        code, out, _ = self.check("--anchor", "0" * len(self.anchor))
        self.assertEqual(code, 2, out)
        self.assertIn("verify-lock: error (exit 2)", out)
        self.assertNotIn("verify-lock: tests locked: pass", out)


class Progress(Folder):
    """collect_run_summary.py: progress.md facts and a task's line counts come from the snapshot log."""

    def head(self):
        """Return the hash `folder_backend.py head` prints."""
        return run_script("folder_backend.py", "--state", self.state, "head")[1].strip()

    @person_only
    def test_progress_shows_the_log_head_and_no_git_facts_and_compare_matches(self):
        code, out, err = self.script("collect_run_summary.py", "progress", self.spec, "--repo", self.folder,
                                     "--stage", "build")
        self.assertEqual((code, err), (0, ""), out)
        text = slurp(os.path.join(self.spec, ".run", "progress.md"))
        self.assertIn(f"Head commit: {self.head()[:7]}", text)
        self.assertIn("Branch: none (no git)", text)
        self.assertIn("Pushed: n/a (no git)", text)
        self.assertIn(f"Production repo: {self.folder}", text)
        code, out, _ = self.script("collect_run_summary.py", "progress", self.spec, "--repo", self.folder,
                                   "--compare")
        self.assertEqual(code, 0, out)
        self.snapshot()
        code, out, _ = self.script("collect_run_summary.py", "progress", self.spec, "--repo", self.folder,
                                   "--compare")
        self.assertEqual(code, 1, out)
        self.assertIn("head commit", out)


    @person_only
    def test_a_commit_that_is_not_a_snapshot_number_adds_no_counts(self):
        code, out, err = self.script("collect_run_summary.py", "record", self.spec, "task", "--task", "T01",
                                     "--path", "small", "--declared", "1", "--actual", "1", "--commit", "a1b2c3d",
                                     "--repo", self.folder)
        self.assertEqual((code, err), (0, ""), out)
        event = json.loads(slurp(os.path.join(self.spec, ".run", "run-log.jsonl")).splitlines()[-1])
        self.assertNotIn("code_added", event)


class GitModeUnchanged(RepoCase):
    """Git mode takes no folder-mode path: the same call answers from git, with or without a folder-mode record."""

    def home(self, text=None):
        """Return an env with a loop home that holds a folder-mode record of the given text (none: no file)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        if text is not None:
            write(folder.name, "folder-mode.json", text)
        return {"ENGINEERING_LOOP_HOME": folder.name}

    def diff(self, env):
        """Add auth/login.py in a commit and run select_checks.py diff from the base commit."""
        write(self.repo, "auth/login.py", "x = 1\n")
        self.commit("login")
        return run_script("select_checks.py", "diff", "--repo", self.repo, "--base", self.base, "--head", "HEAD",
                          env=env)

    def test_a_git_repo_answers_from_git_with_no_record(self):
        code, out, err = self.diff(self.home())
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("changed file auth/login.py", out)

    def test_a_record_for_another_folder_changes_nothing(self):
        record = json.dumps({"/somewhere/else": {"state": "/somewhere/state"}})
        code, out, err = self.diff(self.home(record))
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("changed file auth/login.py", out)

    def test_an_unreadable_record_does_not_stop_a_git_repo(self):
        code, out, err = self.diff(self.home("{not json"))
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("changed file auth/login.py", out)

    def test_an_unreadable_record_does_not_stop_a_run_from_a_subdirectory_of_a_git_repo(self):
        write(self.repo, "auth/login.py", "x = 1\n")
        write(self.repo, "sub/deep/keep.txt", "k\n")
        self.commit("login")
        deep = os.path.join(self.repo, "sub", "deep")
        for text in ("{not json", json.dumps({"/x": 5})):
            code, out, err = run_script("select_checks.py", "diff", "--repo", deep, "--base", self.base,
                                        "--head", "HEAD", env=self.home(text))
            self.assertEqual((code, err), (0, ""), out)
            self.assertIn("changed file auth/login.py", out)

    def test_mode_is_none_for_a_subdirectory_of_a_git_repo_with_an_unreadable_record(self):
        deep = os.path.join(self.repo, "sub", "deep")
        os.makedirs(deep)
        with mock.patch.dict(os.environ, self.home("{not json")):
            self.assertIsNone(loop_folder.mode(deep))

    def test_mode_is_none_for_a_git_repo_and_loads_no_state(self):
        with mock.patch.dict(os.environ, self.home()):
            self.assertIsNone(loop_folder.mode(self.repo))
        with mock.patch.dict(os.environ, self.home("{not json")):
            self.assertIsNone(loop_folder.mode(self.repo))

    def test_the_head_and_pushed_facts_still_come_from_git(self):
        _, project = self.specs_repo()
        code, out, err = run_script("collect_run_summary.py", "progress", os.path.join(project, "001-x"),
                                    "--repo", self.repo, "--stage", "build", env=self.home())
        self.assertEqual((code, err), (0, ""), out)
        text = slurp(os.path.join(project, "001-x", ".run", "progress.md"))
        self.assertIn(f"Head commit: {self.base[:7]}", text)
        self.assertIn("Branch: main", text)


if __name__ == "__main__":
    unittest.main()
