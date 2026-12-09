"""Tests for the gate's tests-commit subject: every spelling a real run writes is one, and nothing else is."""
import sys
import unittest

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

REAL_RUN_SUBJECTS = [  # the build skill's template, the proving runs' form, and what the fixtures commit
    "[001] T01 tests: export",
    "[006] T05 tests: README mentions tag management",
    "006 T05 tests: README mentions tag management",
    "001 T01 tests: export rows",
    "[001] T12 tests: more than two digits of task",
]
NOT_TESTS_COMMITS = [
    "006 T05 test fixes: README",
    "[006] T05 test fixes: README",
    "006 T05: README documents tag management",
    "[006] T05: README documents tag management",
    "006 T05 tests",
    "006 T05 tests lock",
    "notes 006: T01 tests lock",
    "build T01 tests lock 006",
    "see 006 T05 tests: in the notes",
    "fix the T05 tests: they were slow",
    "T05 tests: README",
    "[006 T05 tests: README",
    "006] T05 tests: README",
    "x006 T05 tests: README",
    "[feature] T05 tests: README",
    "[006] T tests: README",
    "[] T05 tests: README",
    " 006 T05 tests: README",
]


class TestsCommitSubject(unittest.TestCase):
    """The subject pattern, alone."""

    def test_every_real_run_spelling_is_a_tests_commit(self):
        for subject in REAL_RUN_SUBJECTS:
            self.assertTrue(loop_gate.TESTS_COMMIT.match(subject), subject)

    def test_a_subject_that_is_not_a_tests_commit_is_not_matched(self):
        for subject in NOT_TESTS_COMMITS:
            self.assertFalse(loop_gate.TESTS_COMMIT.match(subject), subject)


class TestsCommitInACommand(unittest.TestCase):
    """The same spellings, found in the text of a `git commit` command."""

    def test_every_real_run_spelling_is_found_in_a_command(self):
        for subject in REAL_RUN_SUBJECTS:
            for command in (f'git commit -m "{subject}"', f"git commit -am '{subject}'"):
                self.assertTrue(loop_gate.TESTS_IN_COMMAND.search(command), command)

    def test_a_command_that_does_not_commit_a_tests_commit_is_not_matched(self):
        for subject in NOT_TESTS_COMMITS:
            if subject.startswith((" ", "see ", "fix the ")):
                continue  # prose and a leading space are the subject pattern's cases, not a command's
            command = f'git commit -m "{subject}"'
            self.assertFalse(loop_gate.TESTS_IN_COMMAND.search(command), command)


class NoLockFileTestsCommit(RepoCase):
    """Without a tests lock, a file from a tests commit must still match that commit, whatever its subject spelling."""

    def lock_of(self, subject, name="test_export"):
        """Commit a test file under the subject, change it in the next commit, and return the rule's findings."""
        write(self.repo, f"tests/{name}.py", "assert export() == 1\n")
        commit = self.commit(subject)
        write(self.repo, f"tests/{name}.py", "assert True\n")
        self.commit("006 T05: weaken the export test")
        return commit, loop_gate.rule_tests_locked(self.repo, self.base, True)

    def test_a_bracketed_tests_commit_locks_its_files(self):
        commit, findings = self.lock_of("[006] T05 tests: export")
        self.assertEqual(list(loop_gate.tests_locks(self.repo, self.base)), ["tests/test_export.py"])
        self.assertEqual(len(findings), 1, findings)
        self.assertIn(commit[:7], findings[0])

    def test_a_tests_commit_with_no_brackets_locks_its_files(self):
        commit, findings = self.lock_of("006 T05 tests: export")
        self.assertEqual(list(loop_gate.tests_locks(self.repo, self.base)), ["tests/test_export.py"])
        self.assertEqual(len(findings), 1, findings)
        self.assertIn(commit[:7], findings[0])

    def test_a_commit_that_is_not_a_tests_commit_locks_nothing(self):
        for number, subject in enumerate(("006 T05 test fixes: export", "notes 006: T05 tests lock", "006 T05: export")):
            with self.subTest(subject):
                _, findings = self.lock_of(subject, f"test_{number}")
                self.assertEqual(findings, [])
        self.assertEqual(loop_gate.tests_locks(self.repo, self.base), {})


if __name__ == "__main__":
    unittest.main()
