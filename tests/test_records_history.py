"""What a person does in the records' own git holds: a commit is never taken off the branch while git can't say that it
does not go forward, and a branch may be renamed."""
import os
import re
import shlex
import subprocess
import unittest

from helpers import write
from test_records_witness import SPEC, Witnessed, witness


class Own(Witnessed):
    """The records' own git, as a person uses it."""

    def notes(self, *args):
        """Run git in the records' repository."""
        return self.git(*args, repo=self.specs)

    def tip(self):
        return self.notes("rev-parse", "HEAD")

    def rel(self, name):
        return os.path.relpath(self.path(name), self.specs)

    def better(self):
        """Commit a better spec; return the commit."""
        write(self.project, SPEC, "# Spec, better\n")
        return self.noted("better")

    def stopped(self, *names):
        """Assert that a look stops, with words that name these; return them."""
        with self.assertRaises(witness.Unvouched) as caught:
            self.held()
        for name in names:
            self.assertIn(name, str(caught.exception))
        return str(caught.exception)

    def typed(self, line):
        """Run a command of the words as it is printed."""
        return subprocess.run(shlex.split(line), capture_output=True, text=True, check=True).stdout


class Commits(Own):
    """A person's commit and a copy that can't take it."""

    def test_a_lock_left_in_the_copy_takes_no_commit_away(self):
        self.held()
        mine, lock = self.better(), os.path.join(self.store().path, "refs", "past", "main.lock")
        write(os.path.dirname(lock), "main.lock", "")
        self.stopped("main.lock", "Nothing was changed", "removes that lock file")
        self.assertEqual(mine, self.tip())
        os.remove(lock)
        self.assertEqual("", self.held())
        self.assertEqual(mine, self.tip())

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() != 0, "only root gives files away")
    def test_a_project_of_another_user_keeps_its_commit(self):
        self.held()
        mine = self.better()
        for top, folders, files in os.walk(self.specs):
            for name in [top, *(os.path.join(top, one) for one in folders + files)]:
                os.chown(name, 1000, 1000, follow_symlinks=False)
        self.stopped("ownership", "Nothing was changed", "gives the folder to the user")
        ref = os.path.join(self.specs, ".git", "refs", "heads", "main")
        with open(ref, encoding="ascii") as handle:
            self.assertEqual(mine, handle.read().strip())

    def test_a_damaged_object_takes_no_commit_away(self):
        self.held()
        mine = self.better()
        path = os.path.join(self.specs, ".git", "objects", mine[:2], mine[2:])
        os.chmod(path, 0o600)
        with open(path, "wb") as handle:
            handle.write(b"damaged")
        self.stopped("Nothing was changed")
        with open(os.path.join(self.specs, ".git", "refs", "heads", "main"), encoding="ascii") as handle:
            self.assertEqual(mine, handle.read().strip())

    def test_the_words_bring_a_commit_back_that_was_left_behind(self):
        self.noted("the lock")
        self.held()
        self.notes("commit", "-q", "--amend", "-m", "another past")
        other = self.tip()
        said = self.back("their git history")
        self.typed(re.search(r"To have it back as a branch: (.+?)\. The history", said).group(1))
        self.assertIn(other, self.notes("for-each-ref", "--format=%(objectname)", "refs/heads"))
        self.assertEqual("", self.held())

    def test_a_step_back_leaves_no_commit_behind(self):
        self.noted("the lock")
        self.held()
        self.notes("reset", "-q", "--hard", "HEAD~1")
        self.assertNotIn("To have it back", self.back("their git history"))


class Branches(Own):
    """The branch the records stand on."""

    def test_a_renamed_branch_is_followed(self):
        self.held()
        mine = self.better()
        self.notes("branch", "-m", "main", "trunk")
        self.assertEqual("", self.held())
        self.assertEqual("", self.held())
        self.assertEqual(mine, self.tip())
        self.notes("reset", "-q", "--soft", "HEAD~1")  # what holds for one name holds for the other
        self.assertIn("their git history", self.back())
        self.assertEqual((mine, "trunk"), (self.tip(), self.notes("rev-parse", "--abbrev-ref", "HEAD")))

    def test_a_renamed_branch_with_another_past_is_not_followed(self):
        last = self.noted("the lock")
        self.held()
        self.notes("branch", "-m", "main", "trunk")
        self.notes("commit", "-q", "--amend", "-m", "another past")
        for _ in range(2):  # a look that stops leaves nothing that a second one would go by
            said = self.stopped("the branch trunk")
        self.typed(said.split("switches back: ")[1])
        self.assertIn("their git history", self.back())
        self.assertEqual(last, self.tip())

    def test_another_branch_beside_the_known_one_is_not_followed(self):
        self.noted("the lock")
        self.held()
        self.notes("checkout", "-q", "-b", "other")
        self.better()
        self.typed(self.stopped("the branch other").split("switches back: ")[1])
        self.assertEqual("", self.held())

    def test_the_words_end_a_rebase_or_a_bisect(self):
        self.noted("the lock")
        self.better()
        self.held()
        for words in (("-c", "sequence.editor=sed -i.bak 1s/pick/edit/", "rebase", "-q", "-i", "HEAD~1"),
                      ("bisect", "start", "HEAD", "HEAD~2")):
            with self.subTest(words=words[-4]):
                self.notes(*words)
                self.typed(self.stopped("no branch").split("switches back: ")[1])
                self.assertEqual("main", self.notes("rev-parse", "--abbrev-ref", "HEAD"))
                self.assertEqual("", self.held())

    def test_a_branch_that_is_gone_is_named_with_a_command_that_works(self):
        self.held()
        self.notes("checkout", "-q", "--detach")
        self.notes("branch", "-q", "-D", "main")
        self.typed(self.stopped("no branch").split("switches back: ")[1])
        self.assertEqual("", self.held())


del Witnessed
if __name__ == "__main__":
    unittest.main()
