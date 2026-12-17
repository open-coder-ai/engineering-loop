"""C-G3 row 7: the commit rules read what the commit holds. A plain `git commit` and the git pre-commit hook judge the
index, so a staged edit of a locked test is caught though the work tree was put back, and an unstaged edit no longer
refuses a commit that does not include it; `-a`, a pathspec, `-i`/`-o` and a command that stages first still read the
work tree, as before."""
import os

from helpers import RepoCase, write
import test_gate_lock_catch_up
from test_e2e_run import Run

SOURCE = "def export(rows):\n    return 'x'\n"


class CommitReadsTheIndex(RepoCase):
    """A run that has locked its first task's tests, then an edit of the locked test in the index or the work tree."""

    def setUp(self):
        """Bring a run through its first tests commit and the lock."""
        super().setUp()
        self.run_ = Run(self, checked=False).through("plan")
        self.run_.t01_tests()
        with open(os.path.join(self.repo, "tests", "test_export.py"), encoding="utf-8") as handle:
            self.original = handle.read()

    def staged_edit(self, restore):
        """Edit the locked test and stage it; with restore, put the work tree file back as it was."""
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.git("add", "tests/test_export.py")
        if restore:
            write(self.repo, "tests/test_export.py", self.original)

    def hook_says(self, command):
        """Return the gate hook's refusal reason for a command, or None when it lets it through."""
        answer = self.run_.hook(command)
        return answer["hookSpecificOutput"]["permissionDecisionReason"] if answer else None

    def hook_check(self):
        """Run the check the git pre-commit hook runs; return (exit code, output)."""
        return self.run_.script("loop_gate.py", "check", "commit", "--git-hook")

    def test_a_staged_edit_of_a_locked_test_is_refused_though_the_work_tree_was_put_back(self):
        self.staged_edit(restore=True)
        code, out = self.hook_check()
        self.assertEqual(code, 1, out)
        self.assertIn("tests locked: tests/test_export.py", out)
        self.assertIn("tests locked", self.hook_says('git commit -m "[001] T01: export rows"') or "")

    def test_an_unstaged_edit_does_not_refuse_a_commit_that_leaves_it_out(self):
        write(self.repo, "tests/test_export.py", "assert True\n")  # edited in the work tree, not staged
        write(self.repo, "src/reports/export.py", SOURCE)
        self.git("add", "src/reports/export.py")
        code, out = self.hook_check()
        self.assertEqual(code, 0, out)
        self.assertIsNone(self.hook_says('git commit -m "[001] T01: export rows"'))

    def test_a_message_that_says_add_merge_reset_or_clean_does_not_make_the_commit_read_the_work_tree(self):
        write(self.repo, "tests/test_export.py", "assert True\n")  # unstaged
        write(self.repo, "src/reports/export.py", SOURCE)
        self.git("add", "src/reports/export.py")
        for message in ("[001] T01: add export rows", "[001] T01: merge the rows", "[001] T01: reset the rows",
                        "[001] T01: clean the rows", "[001] T01: rm and mv the rows"):
            with self.subTest(message=message):
                self.assertIsNone(self.hook_says(f'git commit -m "{message}"'))
        self.assertIn("tests locked", self.hook_says('git add -A && git commit -m "[001] T01: add rows"') or "")
        self.assertIn("tests locked", self.hook_says('git -C . add x; git commit -m "[001] T01: rows"') or "")

    def test_a_commit_that_takes_the_work_tree_is_still_judged_by_it(self):
        write(self.repo, "tests/test_export.py", "assert True\n")
        write(self.repo, "src/reports/export.py", SOURCE)
        self.git("add", "src/reports/export.py")
        for command in ('git commit -am "[001] T01: export rows"', 'git commit -a -m "[001] T01: export rows"',
                        'git commit --all -m "[001] T01: export rows"',
                        'git commit -m "[001] T01: export rows" tests/test_export.py',
                        'git commit -o tests/test_export.py -m "[001] T01: export rows"',
                        'git commit -i tests/test_export.py -m "[001] T01: export rows"',
                        'git add tests/test_export.py && git commit -m "[001] T01: export rows"',
                        'git -C . add -A; git commit -m "[001] T01: export rows"'):
            with self.subTest(command=command):
                self.assertIn("tests locked", self.hook_says(command) or "")

    def test_a_staged_edit_is_caught_when_the_tests_have_no_lock_file_too(self):
        os.remove(os.path.join(self.run_.folder, "tests-lock.json"))
        self.staged_edit(restore=True)
        code, out = self.hook_check()
        self.assertEqual(code, 1, out)
        self.assertIn("tests locked: tests/test_export.py", out)
        self.assertIn("tests locked", self.hook_says('git commit -m "[001] T01: export rows"') or "")
        self.git("reset", "-q")
        write(self.repo, "tests/test_export.py", "assert True\n")  # unstaged only
        write(self.repo, "src/reports/export.py", SOURCE)
        self.git("add", "src/reports/export.py")
        self.assertEqual(self.hook_check()[0], 0)
        self.assertIsNone(self.hook_says('git commit -m "[001] T01: export rows"'))

    def test_the_everyday_commit_of_unlocked_work_passes(self):
        write(self.repo, "src/reports/export.py", SOURCE)
        self.git("add", "src/reports/export.py")
        self.assertEqual(self.hook_check()[0], 0)
        self.assertIsNone(self.hook_says('git commit -m "[001] T01: export rows"'))

    def test_a_git_command_that_may_stage_before_the_commit_makes_it_read_the_work_tree(self):
        write(self.repo, "tests/test_export.py", "assert True\n")  # unstaged locked-test edit
        write(self.repo, "src/reports/export.py", SOURCE)
        self.git("add", "src/reports/export.py")
        for staging in ("git stage -A", "git stage tests/test_export.py", "git -c alias.a=add a -A",
                        "git -calias.a=add a -A", "git unknown-subcommand", "git a -A"):
            with self.subTest(staging=staging):
                self.assertIn("tests locked", self.hook_says(f'{staging} && git commit -m "[001] T01: rows"') or "")
        self.assertIn("tests locked", self.hook_says('git stage tests/test_export.py; git commit -m "[001] T01: rows"')
                      or "")
        for harmless in ("git status", "git diff --stat", "git log -1", "git -C . status"):
            with self.subTest(harmless=harmless):
                self.assertIsNone(self.hook_says(f'{harmless} && git commit -m "[001] T01: rows"'))


class MergeDropsALockedTest(test_gate_lock_catch_up.CatchUp):
    """A merge brings a locked test; taking it out of the index and committing is refused (the check reads MERGE_HEAD)."""

    def test_a_merge_commit_that_drops_the_locked_test_the_merge_brings_is_refused_and_one_that_keeps_it_passes(self):
        self.conflicted_merge()
        self.assertEqual(self.hook(test_gate_lock_catch_up.COMMIT), "")
        self.git("rm", "-q", "--cached", test_gate_lock_catch_up.LOCKED, repo=self.mine)
        self.assertIn(test_gate_lock_catch_up.EDITS, self.hook(test_gate_lock_catch_up.COMMIT))


for _name in dir(test_gate_lock_catch_up.CatchUp):
    if _name.startswith("test_"):
        setattr(MergeDropsALockedTest, _name, None) if _name not in vars(MergeDropsALockedTest) else None
