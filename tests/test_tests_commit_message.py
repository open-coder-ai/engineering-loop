"""Tests for the gate reading the subject of the commit being made, wherever the commit takes its message from."""
import json
import os
import sys
import tempfile
import unittest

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

    def test_a_commit_that_concludes_a_merge_is_not_judged(self):
        self.git("stash", "-q")
        self.git("checkout", "-q", "main")
        write(self.repo, "other.txt", "main moved\n")
        self.commit("main moves")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        self.assertTrue(loop_gate.merging(self.repo))
        self.git("stash", "pop", "-q")
        self.assertFalse(self.refused("git commit -am \"Merge branch 'main' into loop/001-export\""))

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

    def test_a_file_the_same_command_writes_is_not_read(self):
        write(self.folder, "msg.txt", "stale subject\n")
        self.assertIsNone(self.read(["-F", "msg.txt"], "echo new > msg.txt && git commit -F msg.txt"))


class MergeAndRevert(RepoCase):
    """Without a tests lock, a merge of the base is not the run editing its tests; a revert of a tests commit is."""

    def setUp(self):
        """Make main hold a test file, then a loop branch that changes it in a tests commit."""
        super().setUp()
        write(self.repo, "tests/test_export.py", "assert export() == 0\n")
        self.main = self.commit("add the export test")
        self.git("checkout", "-q", "-b", "loop/001-export")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.tests = self.commit("001 T01 tests: export")

    def merge_base_change(self):
        """Change the test on main in a commit that touches another line, and merge main into the branch."""
        self.git("checkout", "-q", "main")
        write(self.repo, "tests/test_other.py", "assert other()\n")
        self.commit("main gains a test")
        write(self.repo, "tests/test_export.py", "assert export() == 0  # reformatted on main\n")
        self.commit("main reformats the export test")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "-q", "--no-edit", "-X", "theirs", "main")

    def test_a_merge_of_the_base_that_changes_a_locked_test_is_not_refused(self):
        self.merge_base_change()
        self.assertNotEqual(self.git("show", "HEAD:tests/test_export.py"), "assert export() == 1")
        base = self.git("merge-base", "HEAD", "main")
        self.assertEqual(loop_gate.rule_tests_locked(self.repo, base, True), [])

    def test_a_commit_of_the_branch_that_changes_a_locked_test_is_still_refused_after_a_merge(self):
        self.merge_base_change()
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.commit("001 T02: weaken")
        base = self.git("merge-base", "HEAD", "main")
        self.assertEqual(len(loop_gate.rule_tests_locked(self.repo, base, True)), 1)

    def test_a_revert_of_a_tests_commit_is_refused(self):
        self.git("revert", "--no-edit", self.tests)
        self.assertEqual(len(loop_gate.rule_tests_locked(self.repo, self.base, True)), 1)


if __name__ == "__main__":
    unittest.main()
