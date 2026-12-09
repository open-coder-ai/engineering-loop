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
    "[tag-mgmt] T05 tests: the build skill's template with a feature name",
    "fixup! 006 T05 tests: README mentions tag management",
    "squash! [006] T05 tests: README mentions tag management",
    "test: 006 T05 tests: README mentions tag management",  # the form the build skill writes now
    "test: 001 T01 tests: export rows",
    "test: [tag-mgmt] T05 tests: a feature name in brackets",
    "test: 006 T12 tests: more than two digits of task",
    "fixup! test: 006 T05 tests: README mentions tag management",
    "squash! test: [006] T05 tests: README mentions tag management",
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
    "[006] T tests: README",
    "[] T05 tests: README",
    " 006 T05 tests: README",
    "fixup! 006 T05: README documents tag management",
    "Revert \"006 T05 tests: README mentions tag management\"",
    "tag-mgmt T05 tests: no brackets and a name: not measured in any run, and ambiguous with prose",
    "[Tag_Mgmt] T05 tests: not a feature name",
    "test: 006 T05 README mentions tag management",  # a task commit of type test is not a tests commit
    "test: 006 T05 test fixes: README",
    "feat: 006 T05 tests: a task of another type",
    "test:006 T05 tests: README",
    "test:  006 T05 tests: README",
    "Test: 006 T05 tests: README",
    "test(x): 006 T05 tests: README",
    "test: T05 tests: README",
    "test: x006 T05 tests: README",
    "fix test: 006 T05 tests: README",
    "chore: notes 006 T05 tests locked",
]


class TestsCommitSubject(unittest.TestCase):
    """The subject pattern, alone."""

    def test_every_real_run_spelling_is_a_tests_commit(self):
        for subject in REAL_RUN_SUBJECTS:
            self.assertTrue(loop_gate.TESTS_COMMIT.match(subject), subject)

    def test_a_subject_that_is_not_a_tests_commit_is_not_matched(self):
        for subject in NOT_TESTS_COMMITS:
            self.assertFalse(loop_gate.TESTS_COMMIT.match(subject), subject)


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

    def test_a_conventional_tests_commit_locks_its_files(self):
        commit, findings = self.lock_of("test: 006 T05 tests: export")
        self.assertEqual(list(loop_gate.tests_locks(self.repo, self.base)), ["tests/test_export.py"])
        self.assertEqual(len(findings), 1, findings)
        self.assertIn(commit[:7], findings[0])

    def test_a_task_commit_of_type_test_locks_nothing(self):
        _, findings = self.lock_of("test: 006 T05 export")
        self.assertEqual(findings, [])
        self.assertEqual(loop_gate.tests_locks(self.repo, self.base), {})

    def test_a_commit_that_is_not_a_tests_commit_locks_nothing(self):
        subjects = ("006 T05 test fixes: export", "notes 006: T05 tests lock", "006 T05: export",
                    "chore: notes 006 T05 tests locked")
        for number, subject in enumerate(subjects):
            with self.subTest(subject):
                _, findings = self.lock_of(subject, f"test_{number}")
                self.assertEqual(findings, [])
        self.assertEqual(loop_gate.tests_locks(self.repo, self.base), {})


if __name__ == "__main__":
    unittest.main()
