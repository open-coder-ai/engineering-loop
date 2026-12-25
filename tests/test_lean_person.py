"""Days on which the person merges, rebases, deletes or renames the run's branch, or commits on it."""
import unittest

from helpers import write
from lean_walk import LeanWalk, commands, named, next_line
import test_lean_words

GONE, APART = "this run's branch loop/slug is gone", "went different ways"
IN_MAIN = "already in origin/main"


class Person(LeanWalk):
    """What the run says after the person's own git, and that the way it offers out works."""

    to_end, opened = test_lean_words.Ending.to_end, test_lean_words.Ending.opened

    def built(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return out

    def to_push(self):
        return self.follow(self.to_end())

    def own(self, name="note.txt"):
        write(self.repo, name, "mine\n")
        self.git("add", name)
        self.git("commit", "-q", "-m", "my own note")

    def main_moves(self):
        self.git("checkout", "-q", "main")
        self.own()
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "loop/slug")

    def delete_local(self):
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", "loop/slug")

    def on_origin(self):
        return self.git("ls-remote", "origin", "refs/heads/loop/slug").split("\t")[0]

    def stopped_for_the_person(self, out, words):
        self.assertIn(words, out)
        self.assertEqual(commands(out), [], out)
        self.assertNotIn("Nothing was changed, so", out)
        self.assertNotIn("Committed.", out)


class Gone(Person):
    """The branch with the run's work is not there."""

    def test_deleted_with_its_commit_mid_build_is_said_and_can_be_brought_back(self):
        out = self.built()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "wip")
        commit = self.git("rev-parse", "HEAD")
        self.delete_local()
        said = self.step(self.first(), code=1)
        self.stopped_for_the_person(said, GONE)
        self.assertEqual(self.git("branch", "--list", "loop/slug"), "", "nothing was made anew")
        self.git("branch", "loop/slug", commit)
        self.assertIn("DO:", self.step(next_line(out)))
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)

    def test_making_the_branch_again_from_here_goes_on(self):
        self.built()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "wip")
        self.delete_local()
        said = self.step(self.first(), code=1)
        self.git("branch", "loop/slug")
        self.assertNotIn(GONE, self.step(next_line(said)))

    def test_renamed_is_said_and_renaming_back_goes_on(self):
        self.to_push()
        self.git("branch", "-m", "slug-hyphen")
        self.stopped_for_the_person(self.step(self.first(), code=1), GONE)
        self.git("branch", "-m", "loop/slug")
        self.assertIn("DO: git push -u origin loop/slug", self.step(self.first()))

    def test_the_run_can_be_dropped_while_the_branch_is_gone(self):
        self.to_push()
        self.delete_local()
        self.stopped_for_the_person(self.step(self.first(), code=1), GONE)
        self.assertNotIn("Refused", self.shell(self.first().replace(" next slug", " drop slug")))

    def test_merged_by_hand_and_deleted_is_over(self):
        self.to_push()
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "m", "loop/slug")
        self.git("push", "-q", "origin", "main")
        self.git("branch", "-q", "-d", "loop/slug")
        said = self.step(self.first())
        self.stopped_for_the_person(said, IN_MAIN)
        self.assertTrue(next_line(said).startswith("nothing"), said)
        self.assertEqual(self.on_origin(), "")

    def test_a_pushed_branch_deleted_here_is_taken_from_origin(self):
        self.follow(self.to_push())  # push
        commit = self.git("rev-parse", "HEAD")
        self.delete_local()
        out = self.step(self.first())
        self.assertNotIn(GONE, out)
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)

    def test_a_run_that_built_nothing_yet_is_made_anew(self):
        self.step(self.first())
        self.delete_local()
        self.assertIn("points.md", self.step(self.first()))

    def test_the_commit_taken_away_is_not_called_no_change(self):
        self.to_push()
        self.git("reset", "-q", "--hard", "HEAD~1")
        said = self.step(self.first())
        self.assertIn("Reader: the code changed after the look", said)
        said = self.read_step(self.read_step(said))  # shown no change, so it is asked once more
        self.stopped_for_the_person(said, "is no longer on loop/slug")
        self.shell(said[said.index("git merge --ff-only"):].split(", then")[0])
        self.assertIn("DO: git push", self.step(next_line(said)))


class Merged(Person):
    """The default branch already holds the run's commits."""

    def merged(self, *how):
        self.to_push()
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", *how, "loop/slug")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "loop/slug")

    def test_no_push_and_no_pull_request_of_an_empty_branch(self):
        self.merged("--ff-only")
        said = self.step(self.first())
        self.stopped_for_the_person(said, IN_MAIN)
        self.assertTrue(next_line(said).startswith("nothing"), said)

    def test_the_same_after_a_merge_commit(self):
        self.merged("--no-ff", "-m", "m")
        said = self.step(self.first())
        self.stopped_for_the_person(said, IN_MAIN)

    def test_a_run_with_no_change_claims_no_commits_in_main(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.main_moves()
        self.git("merge", "-q", "main")
        for _ in range(6):
            self.assertNotIn(IN_MAIN, out)
            if next_line(out).startswith("nothing"):
                return
            if shown := named(out, "shown.md"):
                self.put(shown, "P1: not done: it was a question\n")
                out = self.step(next_line(out))
            else:
                out = self.follow(out)

    def test_a_default_branch_that_only_moved_is_merged_in_as_before(self):
        self.to_push()
        self.main_moves()
        self.assertIn("DO: git merge origin/main", self.step(self.first()))


class Apart(Person):
    """origin's branch of the run holds commits this one does not."""

    def rewritten(self, rewrite, read=False):
        self.opened()
        rewrite()
        if read:  # the code itself changed: it is read once more
            self.read_step(self.step(self.first()))
        for _ in range(2):
            said = self.step(self.first())
            self.stopped_for_the_person(said, APART)
        return said

    def test_amended_after_the_push(self):
        said = self.rewritten(lambda: self.git("commit", "-q", "--amend", "-m", "better words"))
        self.git("push", "-q", "--force-with-lease", "origin", "loop/slug")  # the person's own
        self.assertNotIn(APART, self.step(next_line(said)))

    def test_rebased_after_the_push(self):
        def rebase():
            self.main_moves()
            self.git("rebase", "-q", "main")
        self.rewritten(rebase, read=True)

    def test_commits_somebody_added_there_are_taken_in(self):
        self.opened()
        self.git("checkout", "-q", "-b", "theirs")
        self.own("extra.txt")
        self.git("push", "-q", "origin", "theirs:loop/slug")
        theirs = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "loop/slug")
        self.git("update-ref", "refs/remotes/origin/loop/slug", "HEAD")  # this clone never saw theirs
        said = self.step(self.first())
        self.assertIn("somebody added to it", said)
        out = self.follow(said)
        self.assertEqual(self.git("rev-parse", "HEAD"), theirs)
        self.assertIn("extra.txt", self.finish(out))

    def test_the_persons_commit_on_top_of_a_pushed_branch_is_pushed_plainly(self):
        self.opened()
        self.own()
        out = self.step(self.first())
        self.assertNotIn(APART, out)
        self.assertNotIn("somebody added", out)

    def test_rebased_before_the_first_push_is_pushed_plainly(self):
        self.to_push()
        self.main_moves()
        self.git("rebase", "-q", "main")
        self.assertIn("DO: git push -u origin loop/slug", self.read_step(self.step(self.first())))


if __name__ == "__main__":
    unittest.main()
