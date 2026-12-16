"""LOCK-FP-2: a conflicted catch-up merge that brings in the exact locked test is not an edit; the LOWs of LOCK-FP-1.

R3e: feature A is merged and project-added after B was cut. B merges origin/project/<split>, gets an add/add conflict on
another file, resolves it and commits. The pre-tool hook must let that commit and the push by, and refuse every other
way a locked test changes. Every case runs through the real hook (a PreToolUse event), as the session meets it.
"""
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
from ctl_patch import patch_locked

import test_gate_lock_not_yet as earlier
from helpers import (
    GIT_IDENTITY,
    SCRIPTS,
    write,
)

sys.path.insert(0, SCRIPTS)
import check_tests_locked
import gate_hooks

LOCKED, TEXT = earlier.LOCKED, earlier.TEXT
EDITS = "this change edits it"
SHARED = "src/shared.py"
COMMIT = "git commit -m merge"
SHALLOW = "shallow clone"
MANY, COMMITS = 40, 500


def sha(text):
    """Return the sha256 of a text, as the lock holds it."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class CatchUp(earlier.NotYetHere):
    """B and A each add src/shared.py, so B's merge of the project branch conflicts on it; A's test comes in clean."""

    def setUp(self):
        """B adds its own src/shared.py; A's second commit on the project branch adds another."""
        super().setUp()
        write(self.mine, SHARED, "mine\n")
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "csv-export: shared", repo=self.mine)
        self.deliver(SHARED, "theirs\n")

    def deliver(self, name, text):
        """Commit a file on the project branch as A's session does, and fetch it into B's checkout."""
        write(self.theirs, name, text)
        self.git("add", "-A", repo=self.theirs)
        self.git("commit", "-q", "-m", f"login: {name}", repo=self.theirs)
        self.git("push", "-q", "origin", "HEAD:refs/heads/project/release-1", repo=self.theirs)
        self.git("fetch", "-q", "origin", repo=self.mine)

    def conflicted_merge(self, resolution="resolved\n"):
        """Start the merge, check that it conflicts on the other file, and resolve that file."""
        merging = subprocess.run(["git", "-C", self.mine, "merge", "--no-commit", "--no-ff", "origin/project/release-1"],
                                 capture_output=True, text=True, env={**os.environ, **GIT_IDENTITY}, check=False)
        self.assertNotEqual(merging.returncode, 0, merging.stdout)
        self.assertIn(SHARED, merging.stdout)
        write(self.mine, SHARED, resolution)
        self.git("add", SHARED, repo=self.mine)

    def test_the_conflicted_catch_up_commit_and_the_push_pass(self):
        self.conflicted_merge()
        self.assertEqual(self.git("show", ":" + LOCKED, repo=self.mine), TEXT.strip())  # the test is staged, exact
        self.assertEqual(self.hook(COMMIT), "")
        self.git("commit", "-q", "-m", "merge", repo=self.mine)
        self.assertEqual(self.hook(earlier.PUSH), "")
        self.assertEqual(self.hook(earlier.MERGE), "")

    def test_the_commit_with_a_locked_test_staged_as_the_lock_holds_it_passes_with_git_commit_a(self):
        self.conflicted_merge()
        self.assertEqual(self.hook("git commit -a -m merge"), "")

    def test_a_conflicted_merge_whose_locked_test_differs_from_the_lock_is_refused(self):
        self.deliver(LOCKED, "edited on the project branch\n")
        self.conflicted_merge()
        refusal = self.hook(COMMIT)
        self.assertIn(EDITS, refusal)
        self.assertIn(earlier.DIFFERS, refusal)

    def test_a_non_merge_commit_that_changes_a_locked_test_is_refused(self):
        self.conflicted_merge()
        self.git("commit", "-q", "-m", "merge", repo=self.mine)
        write(self.mine, LOCKED, "edited\n")
        self.git("add", "-A", repo=self.mine)
        self.assertIn(EDITS, self.hook("git commit -m edit"))
        self.assertIn(EDITS, self.hook("git commit -a -m edit"))
        self.git("commit", "-q", "-m", "edit", repo=self.mine)
        self.assertIn(earlier.DIFFERS, self.hook(earlier.PUSH))

    def test_staged_content_that_matches_the_lock_while_the_working_tree_differs_is_refused(self):
        self.conflicted_merge()
        write(self.mine, LOCKED, "edited after staging\n")
        refusal = self.hook(COMMIT)
        self.assertIn(EDITS, refusal)
        self.assertIn(earlier.DIFFERS, refusal)

    def test_staged_content_that_differs_while_the_working_tree_matches_the_lock_is_refused(self):
        self.conflicted_merge()
        write(self.mine, LOCKED, "staged edit\n")
        self.git("add", LOCKED, repo=self.mine)
        write(self.mine, LOCKED, TEXT)  # the working tree is as locked: only the staged blob is an edit
        self.assertEqual(len(self.check()), 1)
        self.assertTrue(self.said(EDITS))
        self.assertIn(EDITS, self.hook(COMMIT))

    def test_a_correction_recorded_only_in_a_spec_folders_lock_is_not_accepted(self):
        corrected = "corrected\n"
        self.deliver(LOCKED, corrected)
        change = {"task": "T01", "file": LOCKED, "from": sha(TEXT), "to": sha(corrected), "reason": "the rule moved",
                  "approved_by": "reviewer-agent"}
        write(self.mine_folder, "tests-lock.json", json.dumps({"tasks": {"T01": {"files": {LOCKED: sha(corrected)}}},
                                                               "changes": [change]}) + "\n")
        self.conflicted_merge()
        self.assertEqual(self.git("show", ":" + LOCKED, repo=self.mine), corrected.strip())
        self.assertNotIn(earlier.DIFFERS, "\n".join(self.check()))  # the correction is read where it is read
        self.assertIn(EDITS, self.hook(COMMIT))

    def test_staged_edit_restored_in_the_working_tree_is_refused_at_the_commit(self):
        self.conflicted_merge()
        self.git("commit", "-q", "-m", "merge", repo=self.mine)
        write(self.mine, LOCKED, "edit\n")
        self.git("add", LOCKED, repo=self.mine)
        write(self.mine, LOCKED, TEXT)  # git status shows MM: the working tree is as locked, the index is not
        self.assertIn(EDITS, self.hook("git commit -m x"))

    def test_a_mode_change_of_a_locked_test_with_the_same_content_is_refused(self):
        self.conflicted_merge()
        self.git("commit", "-q", "-m", "merge", repo=self.mine)
        if os.name == "nt":  # a Windows work tree has no execute bit for git to read: the mode is staged by name
            self.git("update-index", "--chmod=+x", LOCKED, repo=self.mine)
        else:
            path = os.path.join(self.mine, LOCKED)
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)  # the owner's execute bit alone: git reads it as 755
            self.assertIn(EDITS, self.hook("git commit -a -m chmod"))
            self.git("add", LOCKED, repo=self.mine)
        self.assertIn(EDITS, self.hook("git commit -m chmod"))
        self.git("commit", "-q", "-m", "chmod", repo=self.mine)
        self.assertIn(EDITS, self.hook(earlier.PUSH))

    def test_a_locked_path_that_begins_with_a_colon_is_judged_like_any_other(self):
        name = ":x"
        windows = os.name == "nt"  # git there refuses the path ":x" in any tree, a history made by fast-import too
        if not windows:
            self.many_commits([name], 1, TEXT)  # held once, then gone, written to the history only: no file is ":x"
        write(self.split, "tests-lock.json", json.dumps({"changes": [], "tasks": {self.THEIRS: {"files": {
            LOCKED: sha(TEXT), name: sha("other\n")}}}}) + "\n")
        self.commit_specs("a locked name with a colon")
        answer = self.hook(earlier.PUSH)  # held once, but with other content: not yet here, and no crash
        found = check_tests_locked.blobs_in_history(self.mine, ["HEAD"], [name]).get(name)
        self.assertEqual((answer, found and 1), (answer, None if windows else 1))
        if windows:
            self.assertIsInstance(answer, str)  # a name that was never held is judged, not a crash

    def test_an_unreadable_staged_state_is_an_edit(self):
        self.conflicted_merge()
        self.git("rm", "-q", "--cached", LOCKED, repo=self.mine)  # the locked test is gone from the commit to be
        self.assertIn(EDITS, self.hook(COMMIT))

    def test_the_content_of_the_lock_is_judged_on_what_the_lock_holds_not_on_the_other_files(self):
        self.conflicted_merge()
        write(self.mine, "tests/test_other.py", "another\n")  # an unlocked file changes freely
        self.git("add", "-A", repo=self.mine)
        self.assertEqual(self.hook(COMMIT), "")

    def test_a_history_cut_short_by_a_shallow_clone_is_not_read_as_never_held(self):
        self.git("push", "-q", "origin", "loop/csv-export", repo=self.mine)
        shallow = os.path.join(self.home, "work", self.name, "shallow-b")
        self.git("clone", "-q", self.origin, shallow, repo=self.home)
        self.git("checkout", "-q", "-b", "loop/csv-export", "origin/loop/csv-export", repo=shallow)
        self.assertEqual(self.hook_in(shallow, earlier.PUSH), "")  # whole history: the absence is excused
        self.git("rev-parse", "--is-shallow-repository", repo=shallow)
        write(os.path.join(shallow, ".git"), "shallow", self.git("rev-parse", "main", repo=shallow) + "\n")
        self.assertEqual(self.git("rev-parse", "--is-shallow-repository", repo=shallow), "true")
        self.assertIn(earlier.NOT_FILE, self.hook_in(shallow, earlier.PUSH))
        found = check_tests_locked.project_lock_problems(shallow, self.split, "HEAD", self.MINE)
        self.assertTrue(any(earlier.NOT_FILE in line for line in found), found)

    def test_a_real_shallow_clone_whose_cut_is_under_the_tip_is_not_read_as_never_held(self):
        self.git("push", "-q", "origin", "loop/csv-export", repo=self.mine)
        shallow = os.path.join(self.home, "shallow-clone")
        self.git("clone", "-q", "--depth", "2", "--branch", "loop/csv-export", "file://" + self.origin, shallow,
                 repo=self.home)
        self.assertEqual(self.git("rev-parse", "--is-shallow-repository", repo=shallow), "true")
        found = check_tests_locked.project_lock_problems(shallow, self.split, "HEAD", self.MINE)
        self.assertTrue(any(earlier.NOT_FILE in line for line in found), found)

    def hook_in(self, session, command):
        """Return the hook's refusal reason for a shell command of a session in another checkout, '' when it passes."""
        return (self.answer("Bash", {"command": command}, session=session) or {}).get("permissionDecisionReason", "")

    def test_a_history_git_cannot_read_is_not_read_as_never_held(self):
        real = check_tests_locked.git_run

        def failing(repo, args, *more, **options):
            """Run git, except the log of the locked tests' history fails."""
            if args[:1] == ["log"]:
                return subprocess.CompletedProcess(args, 128, b"", b"fatal: bad object")
            return real(repo, args, *more, **options)

        self.assertEqual(check_tests_locked.project_lock_problems(self.mine, self.split, "HEAD", self.MINE), [])
        with patch_locked("git_run", failing):
            found = check_tests_locked.project_lock_problems(self.mine, self.split, "HEAD", self.MINE)
        self.assertTrue(any(earlier.NOT_FILE in line for line in found), found)

    def test_the_history_is_searched_to_its_start_not_to_500_commits(self):
        write(self.mine, "tests/test_old.py", TEXT)  # the locked content, held once, then more than 500 commits ago
        self.git("add", "-A", repo=self.mine)
        self.git("commit", "-q", "-m", "an old copy", repo=self.mine)
        self.git("rm", "-q", "tests/test_old.py", repo=self.mine)
        self.git("commit", "-q", "-m", "gone", repo=self.mine)
        self.fast_commits("tests/test_old.py", COMMITS + 1, "other {}\n")
        self.assertTrue(check_tests_locked.reached(self.mine, "HEAD", {"tests/test_old.py": sha(TEXT)}))
        self.assertFalse(check_tests_locked.reached(self.mine, "HEAD", {"tests/test_old.py": sha("never\n")}))

    def fast_commits(self, name, count, pattern):
        """Add `count` commits to B's branch, each writing the file, then one more that deletes it again."""
        self.many_commits([name], count, pattern)

    def many_commits(self, names, count, pattern):
        """Add `count` commits to B's branch that each write every file, then one that deletes them: the tree ends as it
        was, so the checkout stays consistent."""
        parent = self.git("rev-parse", "HEAD", repo=self.mine)
        stream = []
        for number in range(count + 1):
            stream.append(f"commit refs/heads/loop/csv-export\ncommitter T <t@t> {1700000000 + number} +0000\n"
                          "data 1\nc\n")
            if number == 0:
                stream.append(f"from {parent}\n")
            for name in names:
                if number < count:
                    body = pattern.format(number)
                    stream.append(f"M 100644 inline {name}\ndata {len(body.encode())}\n{body}\n")
                else:
                    stream.append(f"D {name}\n")
            stream.append("\n")
        done = subprocess.run(["git", "-C", self.mine, "fast-import", "--quiet"], input="".join(stream).encode(),
                              capture_output=True, env={**os.environ, **GIT_IDENTITY}, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_forty_absent_locked_files_with_500_path_commits_each_are_judged_inside_the_hook_budget(self):
        names = [f"tests/test_many_{number:02d}.py" for number in range(MANY)]
        self.many_commits(names, COMMITS, "version {}\n")
        write(self.split, "tests-lock.json", json.dumps({"changes": [], "tasks": {self.THEIRS: {"files": {
            LOCKED: sha(TEXT), **{name: sha("locked\n") for name in names}}}}}) + "\n")
        self.commit_specs("many locked tests")
        self.assertGreater(int(self.git("rev-list", "--count", "HEAD", repo=self.mine)), COMMITS)
        started = time.monotonic()
        refusal = self.hook(earlier.PUSH)
        took = time.monotonic() - started
        print(f"hook push, {MANY} absent locked files, {COMMITS} path commits each: {took:.1f} s "
              f"(budget {gate_hooks.HOOK_BUDGET} s)")
        self.assertEqual(refusal, "")
        self.assertLess(took, gate_hooks.HOOK_BUDGET / 2)
        write(self.split, "tests-lock.json", json.dumps({"changes": [], "tasks": {self.THEIRS: {"files": {
            LOCKED: sha(TEXT), **{name: sha("version 7\n") for name in names}}}}}) + "\n")  # held once, so refused
        self.commit_specs("one of the versions is locked")
        self.assertIn(earlier.NOT_FILE, self.hook(earlier.PUSH))


for _name in dir(earlier.NotYetHere):  # the earlier cases run in their own module
    if _name.startswith("test_") and _name not in CatchUp.__dict__:
        setattr(CatchUp, _name, None)
