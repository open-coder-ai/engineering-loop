"""Tests for the gate reading the subject of the commit being made, wherever the commit takes its message from."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, fake_gh, run_script, write
from test_loop_gate import SPEC

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402


class Run(RepoCase):
    """A loop/001-export branch whose first commit is a tests commit, with its test file edited in the work tree."""

    def setUp(self):
        """Commit the spec, a tests commit and some code; then edit the committed test."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        fake_gh(self, self.env)
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", "# Plan 001: Export\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 spec and plan", repo=self.specs)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.tests = self.commit("001 T01 tests: export")
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("001 T01: export")
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")

    def hook(self, command):
        """Send a pre-tool hook event for a Bash command run in the repo; return the refusal's reason or ''."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def refused(self, command):
        """Say whether the tests-locked rule refused the command."""
        return "tests locked" in self.hook(command)


FORMS = {  # how an agent hands a commit its message, each with the subject in the one place it is read from
    "-m": 'git commit -am "{}"',
    "-F file": "git commit -a -F msg.txt",
    "-F - heredoc": "git commit -a -F - <<EOF\n{}\n\nbody line\nEOF",
    "-m cat heredoc": "git commit -a -m \"$(cat <<'EOF'\n{}\n\nbody line\nEOF\n)\"",
}


class SecondTestsCommit(Run):
    """A new tests commit after a finding edits a committed test; it is correct however its message is given."""

    def command(self, form, subject):
        """Return the command for a form with the subject in its message (the message file is written as needed)."""
        write(self.repo, "msg.txt", subject + "\n\nbody line\n")
        return FORMS[form].format(subject)

    def test_a_commit_that_is_not_a_tests_commit_is_refused_in_every_form(self):
        for form in FORMS:
            with self.subTest(form):
                self.assertTrue(self.refused(self.command(form, "001 T02: weaken the test")))

    def test_a_tests_commit_is_allowed_in_every_form(self):
        for form in FORMS:
            for subject in ("001 T02 tests: export again", "[001] T02 tests: export again"):
                with self.subTest(form=form, subject=subject):
                    self.assertFalse(self.refused(self.command(form, subject)))

    def test_a_message_the_gate_cannot_read_is_not_refused_on_this_rule(self):
        for command in ('git commit -am "$MESSAGE"', "git commit -a", "git commit -a -F -",
                        "git commit -a -F missing.txt", 'git commit -am "$(make_message)"'):
            with self.subTest(command):
                self.assertFalse(self.refused(command))

    def test_a_tests_subject_elsewhere_in_the_command_does_not_exempt_the_commit(self):
        for command in ('echo 001 T01 tests: x; git commit -am "001 T01: fix"',
                        'git commit -am "001 T01: fix" -m "001 T02 tests: a body line"',
                        'git commit -am "001 T01: fix" -m "[001] T02 tests: a body line"',
                        "git commit -a -F - <<EOF\n001 T01: fix\n\n001 T02 tests: a body line\nEOF"):
            with self.subTest(command):
                self.assertTrue(self.refused(command))

    def test_a_commit_that_concludes_a_merge_of_the_base_is_judged_only_for_hand_edits(self):
        self.git("stash", "-q")
        self.git("checkout", "-q", "main")
        write(self.repo, "other.txt", "main moved\n")
        self.commit("main moves")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        self.assertTrue(loop_gate.merging(self.repo, "main"))
        self.assertFalse(self.refused("git commit -m \"Merge branch 'main' into loop/001-export\""))
        self.git("stash", "pop", "-q")  # the test edited by hand in the merge
        self.assertTrue(self.refused("git commit -am \"Merge branch 'main' into loop/001-export\""))

    @unittest.skipIf(os.name == "nt", "needs a FIFO")
    def test_a_message_file_that_is_a_fifo_is_not_read_and_does_not_hang_the_hook(self):
        os.mkfifo(os.path.join(self.repo, "fifo"))
        started = time.monotonic()
        self.assertFalse(self.refused("git commit -a -F fifo"))
        self.assertLess(time.monotonic() - started, 5)

    def test_the_base_branchs_remote_tracking_ref_cannot_be_moved(self):
        head = self.git("rev-parse", "HEAD")
        for command in (f"git update-ref refs/remotes/origin/main {head}",
                        f"git update-ref -d refs/remotes/origin/main",
                        f"git fetch origin +{head}:refs/remotes/origin/main",
                        f"git fetch . {head}:refs/remotes/origin/main",
                        f"git pull . {head}:refs/remotes/origin/main",
                        f"git branch -f -r origin/main {head}",
                        "git branch -D -r origin/main",
                        f"git push . {head}:refs/remotes/origin/main",
                        "git symbolic-ref refs/remotes/origin/main refs/heads/side",
                        "git symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/side"):
            with self.subTest(command):
                self.assertIn("rewrites", self.hook(command))

    def test_the_remote_head_and_the_fetch_refspec_cannot_be_moved(self):
        refspec = "+refs/heads/side:refs/remotes/origin/main"
        for command in ("git remote set-head origin side", "git remote set-head origin -d",
                        "git remote set-head origin --delete",
                        f"git config remote.origin.fetch '{refspec}'",
                        f"git config --add remote.origin.fetch '{refspec}'",
                        f"git config --replace-all remote.origin.fetch '{refspec}'",
                        f"git -c remote.origin.fetch={refspec} fetch origin",
                        f"git -c remote.origin.fetch={refspec} pull",
                        f"git -c remote.origin.fetch={refspec} remote update",
                        "git --config-env=remote.origin.fetch=REFSPEC fetch origin",
                        "git config remote.origin.fetch '+refs/heads/z*:refs/remotes/origin/*'",
                        "git config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/main'",
                        "git config remote.o.fetch '+refs/heads/*:refs/remotes/origin/*'"):
            with self.subTest(command):
                self.assertIn("remote", self.hook(command))
                self.assertTrue(self.hook(command), command)

    def test_set_head_auto_and_the_other_remote_and_fetch_commands_stay_allowed(self):
        for command in ("git remote set-head origin -a", "git remote set-head origin --auto", "git remote -v",
                        "git remote show origin", "git remote update", "git remote prune origin", "git fetch --all",
                        "git fetch --prune", "git config --get remote.origin.fetch",
                        "git config --get-all remote.origin.fetch", "git config remote.origin.fetch",
                        "git config remote.origin.fetch x",
                        "git config remote.origin.fetch '+refs/heads/*:refs/remotes/origin/*'",
                        "git config --add remote.origin.fetch '+refs/heads/main:refs/remotes/origin/main'",
                        "git config --add remote.origin.fetch '+refs/tags/*:refs/tags/*'",
                        "git -c remote.origin.fetch=+refs/heads/*:refs/remotes/origin/* fetch origin"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn("rewrites", reason)
                self.assertNotIn("remote.<name>.fetch", reason)

    def test_an_ordinary_fetch_pull_and_listing_stay_allowed(self):
        for command in ("git fetch", "git fetch origin", "git fetch origin main", "git pull", "git branch -r",
                        "git branch -r --list 'origin/*'", "git symbolic-ref refs/remotes/origin/HEAD",
                        "git update-ref refs/remotes/origin/side HEAD", "git rev-parse refs/remotes/origin/main"):
            with self.subTest(command):
                self.assertNotIn("rewrites", self.hook(command))

    def test_a_fixup_of_a_tests_commit_is_that_tests_commit(self):
        self.assertFalse(self.refused('git commit -am "fixup! 001 T01 tests: export"'))
        self.assertFalse(self.refused('git commit -am "squash! 001 T01 tests: export"'))
        self.assertTrue(self.refused('git commit -am "fixup! 001 T01: export"'))


class SubjectReader(unittest.TestCase):
    """loop_gate.commit_subject: the first line of the message a git commit takes, or None."""

    def setUp(self):
        """Make a folder for message files."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.realpath(folder.name)

    def read(self, args, source=None):
        """Return the subject of git commit with the args."""
        return loop_gate.commit_subject(args, source or " ".join(["git", "commit", *args]), self.folder)

    def test_the_message_options_give_their_first_line(self):
        self.assertEqual(self.read(["-m", "a: b\n\nbody"]), "a: b")
        self.assertEqual(self.read(["-am", "a: b"]), "a: b")
        self.assertEqual(self.read(["-ma: b"]), "a: b")
        self.assertEqual(self.read(["--message", "a: b"]), "a: b")
        self.assertEqual(self.read(["--message=a: b"]), "a: b")
        self.assertEqual(self.read(["-s", "-m", "a: b", "-m", "c: d"]), "a: b")

    def test_a_file_is_read_from_the_folder_with_a_bound(self):
        write(self.folder, "msg.txt", "\n\nfirst line\nsecond\n")
        self.assertEqual(self.read(["-F", "msg.txt"]), "first line")
        self.assertEqual(self.read(["--file=msg.txt"]), "first line")
        write(self.folder, "big.txt", "x" * 200_000)
        self.assertEqual(len(self.read(["-F", "big.txt"])), 65536)

    def test_a_heredoc_is_read_for_dash_f_and_for_a_command_substitution(self):
        self.assertEqual(self.read(["-F", "-"], "git commit -F - <<EOF\nthe subject\n\nbody\nEOF"), "the subject")
        source = "git commit -m \"$(cat <<'EOF'\nthe subject\n\nbody\nEOF\n)\""
        self.assertEqual(self.read(["-m", "$(cat <<'EOF'\n)"], source), "the subject")

    def test_what_cannot_be_read_is_none(self):
        for args, source in ((["-m", "$MESSAGE"], None), (["-m", "$(make)"], None), ([], None), (["-C", "HEAD"], None),
                             (["--amend", "--no-edit"], None), (["-F", "-"], "echo x | git commit -F -"),
                             (["-F", "gone.txt"], None), (["--fixup=abc"], None)):
            with self.subTest(args=args):
                self.assertIsNone(self.read(args, source))

    @unittest.skipIf(os.name == "nt", "needs a FIFO")
    def test_a_file_that_is_not_a_regular_file_is_not_read(self):
        os.mkfifo(os.path.join(self.folder, "fifo"))
        os.mkdir(os.path.join(self.folder, "folder"))
        for name in ("fifo", "folder", "/dev/null"):
            with self.subTest(name):
                self.assertIsNone(self.read(["-F", name]))

    def test_a_file_the_same_command_writes_is_not_read(self):
        write(self.folder, "msg.txt", "stale subject\n")
        self.assertIsNone(self.read(["-F", "msg.txt"], "echo new > msg.txt && git commit -F msg.txt"))


class MergeAndRevert(RepoCase):
    """Without a tests lock, a merge of the base branch is not the run editing its tests; any other merge is judged."""

    BRANCH = "loop/001-export"

    def setUp(self):
        """Put a five-line test on main, then cut a loop branch whose tests commit changes its first line."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name})
        env.start()
        self.addCleanup(env.stop)
        spec = os.path.join(self.project, "001-export")
        write(spec, "spec.md", SPEC)
        write(spec, "plan.md", "# Plan 001: Export\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 spec and plan", repo=self.specs)
        self.lines = ["a = 1", "", "", "", "e = 5"]
        write(self.repo, "tests/test_export.py", "\n".join(self.lines) + "\n")
        self.commit("add the export test")
        self.git("checkout", "-q", "-b", self.BRANCH)
        write(self.repo, "tests/test_export.py", "\n".join(["a = 10", *self.lines[1:]]) + "\n")
        self.tests = self.commit("[001] T01 tests: export")

    def conflicting_merge(self):
        """Merge main into the branch and return the process: it stops on a conflict."""
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.com",
                               "merge", "--no-edit", "main"], capture_output=True, check=False)

    def locked(self, findings):
        """Return the tests-locked findings."""
        return [finding for finding in findings if "tests locked" in finding]

    def pushed(self):
        """Return the tests-locked findings of a push check of the branch."""
        return self.locked(loop_gate.check(self.repo, "push", head="HEAD", branch=self.BRANCH))

    def main_changes_the_last_line(self):
        """Commit a change of the test's last line on main, and come back to the loop branch."""
        self.git("checkout", "-q", "main")
        write(self.repo, "tests/test_export.py", "\n".join([*self.lines[:4], "e = 50"]) + "\n")
        tip = self.commit("main changes the export test")
        self.git("checkout", "-q", self.BRANCH)
        return tip

    def side_branch_weakens_the_test(self):
        """Commit a weakened test on a side branch of the loop branch, and come back to the loop branch."""
        self.git("checkout", "-q", "-b", "side")
        write(self.repo, "tests/test_export.py", "assert True\n")
        weak = self.commit("weaken the export test")
        self.git("checkout", "-q", self.BRANCH)
        return weak

    def test_a_merge_of_the_base_that_changes_a_locked_test_is_allowed_at_push(self):
        self.main_changes_the_last_line()
        self.git("merge", "-q", "--no-ff", "--no-edit", "main")
        self.assertIn("e = 50", self.git("show", "HEAD:tests/test_export.py"))
        self.assertEqual(self.pushed(), [])

    def test_a_merge_of_the_base_in_progress_is_allowed_at_commit(self):
        self.main_changes_the_last_line()
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        self.assertTrue(loop_gate.merging(self.repo, "main"))
        self.assertEqual(self.locked(loop_gate.check(self.repo, "commit", "Merge branch 'main'", asked=True)), [])

    def test_a_weakening_merged_from_a_side_branch_is_refused_at_push(self):
        self.side_branch_weakens_the_test()
        write(self.repo, "src/other.py", "x = 1\n")
        self.commit("001 T01: more code")
        self.git("merge", "-q", "--no-ff", "--no-edit", "side")
        self.assertEqual(len(self.pushed()), 1)

    def test_a_merge_in_progress_of_a_side_branch_is_refused_at_commit(self):
        self.side_branch_weakens_the_test()
        write(self.repo, "src/other.py", "x = 1\n")
        self.commit("001 T01: more code")
        self.git("merge", "-q", "--no-commit", "--no-ff", "side")
        self.assertFalse(loop_gate.merging(self.repo, "main"))
        self.assertEqual(len(self.locked(loop_gate.check(self.repo, "commit", "Merge branch 'side'", asked=True))), 1)

    def test_a_forged_merge_head_does_not_exempt_a_commit(self):
        weak = self.side_branch_weakens_the_test()
        write(self.repo, "tests/test_export.py", "assert True\n")
        write(os.path.join(self.repo, ".git"), "MERGE_HEAD", weak + "\n")
        self.assertFalse(loop_gate.merging(self.repo, "main"))
        self.assertEqual(len(self.locked(loop_gate.check(self.repo, "commit", "weaken it", asked=True))), 1)

    def test_a_weakening_resolved_inside_a_merge_of_the_base_is_refused_at_commit_and_push(self):
        self.main_changes_the_last_line()
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.assertEqual(len(self.locked(loop_gate.check(self.repo, "commit", "Merge branch 'main'", asked=True))), 1)
        self.git("commit", "-q", "-a", "--no-edit")
        self.assertEqual(len(self.pushed()), 1)

    def test_a_forged_merge_head_naming_the_base_does_not_exempt_a_weakening(self):
        tip = self.main_changes_the_last_line()
        write(self.repo, "tests/test_export.py", "assert True\n")
        write(os.path.join(self.repo, ".git"), "MERGE_HEAD", tip + "\n")
        self.assertEqual(loop_gate.merging(self.repo, "main"), [tip])
        self.assertEqual(len(self.locked(loop_gate.check(self.repo, "commit", "weaken it", asked=True))), 1)

    def test_a_weakening_amended_into_a_merge_of_the_base_is_refused_at_push(self):
        self.main_changes_the_last_line()
        self.git("merge", "-q", "--no-ff", "--no-edit", "main")
        self.assertEqual(self.pushed(), [])
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.git("commit", "-q", "-a", "--amend", "--no-edit")
        self.assertEqual(len(self.pushed()), 1)

    def test_a_conflict_in_the_test_resolved_with_the_base_version_is_allowed(self):
        self.git("checkout", "-q", "main")
        write(self.repo, "tests/test_export.py", "\n".join(["a = 99", *self.lines[1:]]) + "\n")
        self.commit("main changes the first line")
        self.git("checkout", "-q", self.BRANCH)
        merged = self.conflicting_merge()
        self.assertNotEqual(merged.returncode, 0)
        self.git("checkout", "--theirs", "tests/test_export.py")
        self.git("add", "-A")
        self.assertEqual(self.locked(loop_gate.check(self.repo, "commit", "Merge branch 'main'", asked=True)), [])
        self.git("commit", "-q", "--no-edit")
        self.assertEqual(self.pushed(), [])

    def test_a_conflict_in_another_file_resolved_by_hand_leaves_the_clean_test_merge_allowed(self):
        self.git("checkout", "-q", "main")
        write(self.repo, "src/other.py", "x = 0\n")
        self.commit("main adds a file")
        self.git("checkout", "-q", self.BRANCH)
        self.git("merge", "-q", "--no-edit", "main")
        write(self.repo, "src/other.py", "x = 1\n")
        self.commit("001 T01: the run edits it")
        self.git("checkout", "-q", "main")
        write(self.repo, "src/other.py", "x = 2\n")
        write(self.repo, "tests/test_export.py", "\n".join([*self.lines[:4], "e = 50"]) + "\n")
        self.commit("main edits both")
        self.git("checkout", "-q", self.BRANCH)
        merged = self.conflicting_merge()
        self.assertNotEqual(merged.returncode, 0)
        write(self.repo, "src/other.py", "x = 3\n")
        self.git("add", "-A")
        self.assertEqual(self.locked(loop_gate.check(self.repo, "commit", "Merge branch 'main'", asked=True)), [])
        self.git("commit", "-q", "--no-edit")
        self.assertEqual(self.pushed(), [])

    def test_a_local_branch_named_like_the_remote_tracking_ref_is_not_the_base(self):
        main = self.git("rev-parse", "main")
        self.git("update-ref", "refs/remotes/origin/main", main)
        self.git("branch", "origin/main", "HEAD")  # refs/heads/origin/main shadows the short name origin/main
        self.assertEqual(self.git("rev-parse", "origin/main"), self.git("rev-parse", "HEAD"))
        paths = {"settings": os.path.join(self.repo, "no-settings.md")}
        ref, base = loop_gate.base_ref(self.repo, paths)
        self.assertEqual((ref, base), ("refs/remotes/origin/main", main))
        write(self.repo, "settings.md", "Default branch: [main]\n")
        paths = {"settings": os.path.join(self.repo, "settings.md")}
        self.assertEqual(loop_gate.base_ref(self.repo, paths), ("refs/remotes/origin/main", main))

    def test_a_replace_ref_does_not_move_the_base_the_lock_is_read_against(self):
        main = self.git("rev-parse", "main")
        child = self.git("commit-tree", f"{main}^{{tree}}", "-p", self.tests, "-m", "main's tree under the tests")
        self.git("replace", main, child)  # replaced, the merge base of HEAD and main is the tests commit
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.commit("001 T02: weaken")
        paths = {"settings": os.path.join(self.repo, "no-settings.md")}
        self.assertEqual(loop_gate.base_ref(self.repo, paths)[1], self.git("rev-parse", f"{self.tests}~1"))
        self.assertEqual(len(self.pushed()), 1)

    def test_a_commit_of_the_branch_that_changes_a_locked_test_is_still_refused_after_a_merge(self):
        self.main_changes_the_last_line()
        self.git("merge", "-q", "--no-ff", "--no-edit", "main")
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.commit("001 T02: weaken")
        self.assertEqual(len(self.pushed()), 1)

    def test_a_revert_of_a_tests_commit_is_refused(self):
        self.git("revert", "--no-edit", self.tests)
        self.assertEqual(len(self.pushed()), 1)

    def test_a_weakening_in_a_commit_whose_message_is_unreadable_is_caught_at_push(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("001 T01: export")
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.git("commit", "-q", "-a", "--amend", "--no-edit")  # --amend --no-edit: the hook reads no message
        self.assertEqual(len(self.pushed()), 1)
        write(self.repo, "tests/test_export.py", "assert False\n")
        self.git("commit", "-q", "-a", "-m", "001 T02: weaken again")  # -m "$MSG": the hook reads no subject
        self.assertEqual(len(self.pushed()), 1)


if __name__ == "__main__":
    unittest.main()
