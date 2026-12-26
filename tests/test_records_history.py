"""What a person does in the records' own git holds: a commit is never taken off the branch while git can't say that it
does not go forward, a branch may be renamed, and a committed removal or rename of a feature counts once its run is
over."""
import os
import re
import shlex
import subprocess
import unittest

from helpers import write
from test_records_steps import Steps
from test_records_witness import LOCK, LOG, SPEC, TOP, Witnessed, witness

NEW = "single/crown"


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


class Files(Own):
    """A file a person takes away with a commit."""

    def take(self, name):
        """Take a file away with a commit."""
        self.notes("rm", "-q", "--", self.rel(name))
        self.notes("commit", "-q", "-m", "away")

    def test_a_file_added_and_removed_between_two_looks_stays_away(self):
        name = f"{TOP}/draft.md"
        write(self.project, name, "# a draft\n")
        self.seen()
        self.noted("a draft")
        self.take(name)
        self.assertEqual("", self.held())
        self.assertFalse(os.path.lexists(self.path(name)))

    def test_a_file_put_back_between_its_removal_and_the_commit_can_be_deleted(self):
        self.held()
        self.notes("rm", "-q", self.rel(SPEC))
        self.back("spec.md (gone)")
        self.notes("commit", "-q", "-m", "no spec")
        self.held()
        os.remove(self.path(SPEC))
        self.assertEqual("", self.held())
        self.assertFalse(os.path.lexists(self.path(SPEC)))

    def test_a_new_text_under_an_old_name_comes_back(self):
        self.held()
        self.take(SPEC)
        self.held()
        write(self.project, SPEC, "# Spec, a new one nobody committed\n")
        self.seen()
        os.remove(self.path(SPEC))
        self.back("spec.md (gone)")
        self.assertEqual("# Spec, a new one nobody committed\n", self.text(SPEC))

    def test_a_file_that_was_never_committed_comes_back_and_the_words_name_the_way(self):
        name = f"{TOP}/draft.md"
        write(self.project, name, "# a draft\n")
        self.seen()
        os.remove(self.path(name))
        self.assertIn(f"git -C {self.specs} rm -r", self.back("draft.md (gone)"))
        self.assertTrue(os.path.lexists(self.path(name)))

    def test_a_committed_removal_of_a_claim_alone_does_not_count(self):
        name = f"{TOP}/claim"
        write(self.project, name, "token: 1\n")
        self.seen()
        self.noted("a claim")
        self.held()
        self.take(name)
        self.back("claim (gone)")
        self.assertEqual("token: 1\n", self.text(name))


class Features(Own):
    """A whole feature folder that a person takes away or renames with a commit."""

    def setUp(self):
        super().setUp()
        self.noted("the feature")
        self.held()

    def over(self):
        """End the feature's run: its working folder goes, and the kept log stays."""
        witness.write(self.home, self.path(f"{TOP}/run-log.jsonl"), "{}\n", "keep")
        witness.remove(self.home, self.path(f"{TOP}/.run"), "the end of the run")
        self.noted("the kept log")
        self.held()

    def take(self):
        """Take the feature away with a commit."""
        self.notes("rm", "-r", "-q", self.rel(TOP))
        self.notes("commit", "-q", "-m", "away")

    def move(self):
        """Rename the feature with a commit."""
        self.notes("mv", self.rel(TOP), self.rel(NEW))
        self.notes("commit", "-q", "-m", "renamed")

    def test_a_committed_removal_counts_once_the_run_is_over(self):
        self.over()
        self.take()
        self.assertIn("single/top was committed in the loop's notes and no run of it is open", self.held())
        self.assertEqual("", self.held())
        self.assertFalse(os.path.lexists(self.path(TOP)))
        write(self.project, LOCK, "{\"tasks\": 0}\n")  # a lock laid there afterwards is nobody's
        self.back("tests-lock.json (not written by the loop)")

    def test_a_removal_that_was_not_committed_does_not_count(self):
        self.over()
        self.notes("rm", "-r", "-q", self.rel(TOP))
        self.back("tests-lock.json (gone)", "spec.md (gone)")
        self.notes("commit", "-q", "-m", "away")
        self.held()
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_the_folder_of_an_open_run_comes_back_whole_and_the_words_say_how_to_end_it(self):
        self.take()
        said = self.held()
        self.assertIn("tests-lock.json (gone)", said)
        self.assertRegex(said, r"single/top.*run.*not over.*keep_run_log\.py")
        self.assertEqual(["# Spec\n", "{\"tasks\": 1}\n", "{\"kind\": \"start\"}\n"],
                         [self.text(name) for name in (SPEC, LOCK, LOG)])
        self.assertEqual("", self.held())

    def test_a_run_whose_spec_was_taken_away_first_is_still_open(self):
        self.notes("rm", "-q", self.rel(SPEC))
        self.notes("commit", "-q", "-m", "no spec")
        self.assertEqual("", self.held())
        self.take()
        self.assertIn("its run is not over", self.held())
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_a_feature_whose_branch_is_there_is_not_over(self):
        self.over()
        self.branch("x")
        self.take()
        said = self.held()
        self.assertRegex(said, r"branch loop/top is still in the project.*squash.*runs: git -C \S+ branch -D loop/top, then")
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))
        self.git("branch", "-D", "loop/top")
        self.noted("back again")
        self.take()
        self.assertIn("single/top was committed in the loop's notes and no run of it is open", self.held())
        self.assertFalse(os.path.lexists(self.path(TOP)))

    def branch(self, text):
        """Give the project a branch loop/top with a commit of its own."""
        self.git("checkout", "-q", "-b", "loop/top")
        write(self.repo, "made.txt", text)
        self.commit("feat: made")
        self.git("checkout", "-q", "main")

    def test_a_merged_branch_that_was_left_lying_keeps_no_run_open(self):
        self.over()
        self.branch("x")
        self.git("merge", "-q", "--no-ff", "-m", "merged", "loop/top")
        self.take()
        self.assertIn("single/top was committed in the loop's notes and no run of it is open", self.held())

    def test_the_command_the_words_name_ends_a_run_that_was_squash_merged(self):
        self.over()
        self.branch("x")
        self.git("merge", "-q", "--squash", "loop/top")
        self.commit("feat: made (#1)")
        self.take()
        self.typed(re.search(r"runs: (.+?), then", self.held()).group(1))
        self.noted("back again")
        self.take()
        self.assertIn("no run of it is open", self.held())
        self.assertFalse(os.path.lexists(self.path(TOP)))

    def test_a_branch_merged_here_alone_is_not_merged_where_there_is_a_remote(self):
        self.over()
        self.branch("x")
        self.git("merge", "-q", "--no-ff", "-m", "merged", "loop/top")
        self.git("remote", "add", "origin", "https://example.com/acme/tool.git")
        self.git("update-ref", "refs/remotes/origin/main", "main~1")
        self.take()
        self.assertIn("branch loop/top is still in the project", self.held())
        self.git("update-ref", "refs/remotes/origin/main", "main")  # as a fetch after the merge there
        self.noted("back again")
        self.take()
        self.assertIn("single/top was committed in the loop's notes and no run of it is open", self.held())

    def test_a_lock_that_is_gone_from_a_folder_that_is_still_there_comes_back(self):
        self.over()
        self.notes("rm", "-r", "-q", "--cached", self.rel(TOP))
        self.notes("commit", "-q", "-m", "no longer in git")
        os.remove(self.path(LOCK))
        self.back("tests-lock.json (gone)")

    def test_a_lock_follows_its_folder_in_a_committed_rename(self):
        self.over()
        self.move()
        self.assertIn("single/top was renamed to single/crown", self.held())
        self.assertEqual("", self.held())
        self.assertFalse(os.path.lexists(self.path(TOP)))
        self.assertEqual("{\"tasks\": 1}\n", self.text(f"{NEW}/tests-lock.json"))
        write(self.project, f"{NEW}/tests-lock.json", "{\"tasks\": 0}\n")
        self.back("crown/tests-lock.json (changed)")

    def test_a_rename_takes_the_true_lock_along(self):
        for text in ("{\"tasks\": 0}\n", None):
            with self.subTest(text=text):
                if os.path.isdir(self.path(f"{TOP}/.run")):
                    self.over()
                self.move()
                os.remove(self.path(f"{NEW}/tests-lock.json"))
                if text:
                    write(self.project, f"{NEW}/tests-lock.json", text)
                self.assertIn("crown/tests-lock.json", self.held())
                self.assertEqual("{\"tasks\": 1}\n", self.text(f"{NEW}/tests-lock.json"))
                self.notes("mv", self.rel(NEW), self.rel(TOP))  # and back, for the next turn
                self.notes("commit", "-q", "-a", "-m", "renamed again")
                self.held()

    def test_an_approval_does_not_follow_a_rename(self):
        witness.write(self.home, self.path(f"{TOP}/approval.json"), "{\"by\": \"Pat\"}\n", "approve")
        self.over()
        self.move()
        self.assertIn("crown/approval.json (not written by the loop)", self.held())
        self.assertFalse(os.path.lexists(self.path(f"{NEW}/approval.json")))
        self.assertEqual("{\"tasks\": 1}\n", self.text(f"{NEW}/tests-lock.json"))

    def test_a_rename_never_lays_a_lock_over_another_feature_s(self):
        self.over()
        witness.write(self.home, self.path(f"{NEW}/tests-lock.json"), "{\"tasks\": \"crown\"}\n", "a step")
        write(self.project, f"{NEW}/spec.md", "# Spec\n")
        self.seen()
        self.take()
        self.held()
        self.assertEqual("{\"tasks\": \"crown\"}\n", self.text(f"{NEW}/tests-lock.json"))

    def test_an_open_run_keeps_its_folder_in_a_rename(self):
        self.move()
        self.assertRegex(self.held(), r"single/top.*run.*not over")
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))
        self.assertFalse(os.path.lexists(self.path(f"{NEW}/tests-lock.json")))


class Stashed(Own):
    """Records that a person has put into a stash."""

    def test_a_look_leaves_a_stash_as_it_is_and_says_how_to_get_it_back(self):
        self.noted("the lock")
        write(self.project, f"{TOP}/ideas.md", "one\n")
        self.put(LOCK, "{\"tasks\": 2}\n")
        self.seen()
        write(self.project, f"{TOP}/ideas.md", "one\ntwo\n")
        self.notes("stash", "-u", "-q")
        said = self.stopped("stash", "Nothing was changed")
        self.assertFalse(os.path.lexists(self.path(f"{TOP}/ideas.md")))
        self.typed(said.split("back first: ")[1])
        self.assertEqual("", self.held())
        self.assertEqual("one\ntwo\n", self.text(f"{TOP}/ideas.md"))
        self.assertEqual("{\"tasks\": 2}\n", self.text(LOCK))

    def test_an_old_stash_keeps_nothing_from_coming_back(self):
        write(self.project, SPEC, "# Spec, tried\n")
        self.notes("stash", "-q")
        self.noted("the lock")
        self.held()
        os.remove(self.path(SPEC))
        self.back("spec.md (gone)")

    def test_a_stash_of_other_files_keeps_nothing_from_coming_back(self):
        self.noted("the lock")
        self.held()
        write(self.project, SPEC, "# Spec, tried\n")
        self.notes("stash", "-q")
        os.remove(self.path(LOCK))
        self.back("tests-lock.json (gone)")


class Reserved(Steps):
    """The name of a feature that was taken away."""

    def test_a_name_whose_folder_still_holds_something_is_refused_in_words(self):
        write(self.project, "single/bare/left.txt", "x\n")
        code, out = self.loop("loop_features.py", "add", "--name", "bare", "--split", "single")
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("left.txt", out)

    def test_a_feature_goes_with_the_commands_the_words_name_and_its_name_is_free_again(self):
        write(self.specs, ".gitignore", ".run/\n")
        write(self.top, "spec.md", "# Spec top\n")
        self.assertEqual(self.lock()[0], 0)
        self.assertEqual(self.loop("collect_run_summary.py", "record", self.top, "lead", "--model", "opus")[0], 0)

        def commit(*words):
            """Commit all there is after a git command."""
            self.git(*words, repo=self.specs)
            self.git("commit", "-q", "-m", "a person's", repo=self.specs)
        rel = os.path.relpath(self.top, self.specs)
        commit("add", "-A")
        commit("rm", "-r", "-q", rel)
        self.assertIn("keep_run_log.py", self.loop("loop_features.py", "list")[1])
        self.assertEqual(self.loop("keep_run_log.py", self.top)[0], 0)
        commit("add", "-A")
        code, out = self.loop("keep_run_log.py", self.top, "--remove-run")
        self.assertEqual(code, 0, out)
        commit("rm", "-r", "-q", rel)
        code, out = self.loop("loop_features.py", "list")
        self.assertIn("no features", out)
        self.assertFalse(os.path.lexists(self.top))
        code, out = self.loop("loop_features.py", "add", "--name", "top", "--split", "single")
        self.assertEqual(code, 0, out)

    def test_the_gate_goes_by_no_feature_that_was_taken_away(self):
        write(self.top, "spec.md", "# Spec top\n")
        self.assertEqual(self.lock()[0], 0)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "all", repo=self.specs)
        self.git("rm", "-r", "-q", os.path.relpath(self.top, self.specs), repo=self.specs)
        self.git("commit", "-q", "-m", "away", repo=self.specs)
        self.loop("loop_features.py", "list")
        self.assertFalse(os.path.lexists(self.top))
        self.git("checkout", "-q", "-b", "loop/top")
        write(self.repo, "tests/test_one.py", "import unittest  # weaker\n")
        self.git("add", "-A")
        code, out = self.loop("loop_gate.py", "check", "commit")
        self.assertNotEqual(code, 0, out)


del Steps, Witnessed
if __name__ == "__main__":
    unittest.main()
