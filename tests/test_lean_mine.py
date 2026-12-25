"""The change is what somebody named: a person's own work stays theirs, staged or not, from opening to pull request."""
import os
import re
import subprocess
import unittest

from helpers import write
from lean_walk import CODE, REQUEST, TEST, LeanWalk, commands, named, next_line

POINTS = ("Request:\n{request}\nP1: slugify joins the words with a hyphen\nFiles: {files}\nTouches: none\n"
          "Assumed: none\n")
NAMED = "slug.py, tests/test_slug.py"
OWN = "X = 1\n\n\n\n\n\n\n\n\nY = 2\n"


class Mine(LeanWalk):
    """A project the person has been working in, and a small run beside their work."""

    def setUp(self):
        super().setUp()
        for name, text in (("other.py", OWN), ("gone.py", "G = 1\n"), ("old.py", "O = 1\n"), ("run.sh", "true\n")):
            write(self.repo, name, text)
        self.commit("the person's files")
        self.git("push", "-q", "origin", "main")

    def work(self):
        """Do what the person had done and not committed."""
        write(self.repo, "other.py", OWN.replace("X = 1", "X = 10"))
        self.git("add", "other.py")
        write(self.repo, "other.py", OWN.replace("X = 1", "X = 10").replace("Y = 2", "Y = 20"))
        self.git("rm", "-q", "gone.py")
        self.git("mv", "old.py", "new.py")
        self.git("update-index", "--chmod=+x", "run.sh")
        write(self.repo, "todo.txt", "mine\n")

    def state(self):
        """Return the person's work as git sees it, the run's files left out."""
        ours = ("slug.py", "tests/test_slug.py")
        rows = self.git("status", "--porcelain", "--untracked-files=all").splitlines()
        return ([row for row in rows if row[3:] not in ours], self.git("diff", "--cached", "other.py"),
                self.git("diff", "other.py"))

    def committed(self):
        """Return the files the run's commits touch."""
        return sorted(self.git("diff", "--name-only", "--no-renames", "origin/main...HEAD").split())

    def to_build(self, files=NAMED, *flags, asks=False):
        """Open a run and give points naming these files; return the step that follows."""
        out = self.step(self.first(*flags))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST, files=files))
        return self.yes(named(out, "points.md"), next_line(out)) if asks else self.step(next_line(out))

    def built(self, out, shown="P1: tests/test_slug.py::test_words\n", code=CODE):
        """Do the builder's work and have it checked; return the step that follows the check."""
        self.build(out, code=code, shown=shown)
        out = self.step(next_line(out))
        if "Left out, because nobody named them" in out:
            out = self.step(next_line(out))
        return self.read_step(out)


class TheirWork(Mine):
    """What was there before the run."""

    def test_nothing_of_it_is_committed_pushed_or_changed(self):
        self.work()
        before = self.state()
        out = self.to_build()
        out = self.finish(self.built(out))
        self.assertIn("The run is over.", out)
        self.assertEqual(self.committed(), ["slug.py", "tests/test_slug.py"])
        self.assertEqual(self.state(), before, "both hunks still as they were staged, the rest too")

    def test_the_points_step_names_it_and_asks_once(self):
        self.work()
        out = self.step(self.first())
        self.assertIn("Uncommitted before the run: gone.py, new.py, old.py, other.py, run.sh.", out)
        self.assertIn("Ask before naming one: it goes into the pull request.", out)

    def test_with_no_questions_it_stops_only_when_the_points_name_such_a_file(self):
        self.work()
        out = self.step(self.first("--no-questions"))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST, files=NAMED + ", other.py"))
        out = self.step(next_line(out), code=1)
        self.assertIn("`other.py`", out)
        self.assertIn("commit or stash", out)

    def test_one_the_points_name_is_in_the_commit_and_said(self):
        write(self.repo, "other.py", OWN.replace("X = 1", "X = 10"))
        out = self.to_build(NAMED + ", other.py", asks=True)
        out = self.built(out)
        out = self.finish(out)
        self.assertEqual(self.committed(), ["other.py", "slug.py", "tests/test_slug.py"])
        self.assertIn("other.py held changes from before the run and is in the commit", out)
        self.assertIn("other.py held changes from before the run", self.body())

    def body(self):
        """Return the pull request's text."""
        (found,) = [os.path.join(top, "pr-body.md") for top, _, names in os.walk(self.project) if "pr-body.md" in names]
        with open(found, encoding="utf-8") as handle:
            return handle.read()

    def test_one_the_builder_changed_without_it_being_named_is_said_by_the_fix_step(self):
        write(self.repo, "notes.py", "def joined(text):\n    return text\n")
        out = self.to_build()
        write(self.repo, "notes.py", "def joined(text):\n    return '-'.join(text.lower().split())\n")
        self.build(out, code="from notes import joined\n\n\ndef slugify(text):\n    return joined(text)\n")
        out = self.step(next_line(out))
        self.assertIn("`notes.py` was there before the run", out)


    def test_the_guard_refuses_a_commit_of_their_tracked_change(self):
        self.work()
        self.to_build()
        answer = self.gate("git commit -m theirs -- other.py")
        self.assertIn("other.py was the person's before the run", answer)

    def test_what_the_person_committed_themselves_since_is_no_longer_theirs(self):
        write(self.repo, "other.py", OWN.replace("X = 1", "X = 10"))
        out = self.to_build()
        self.git("commit", "-q", "-m", "their own", "--", "other.py")
        write(self.repo, "other.py", OWN.replace("X = 1", "X = 10").replace("Y = 2", "Y = 3"))
        self.assertNotIn("was the person's", self.gate("git commit -m builder -- other.py"), "the guard agrees")
        out = self.finish(self.built(out, shown="P1: tests/test_slug.py::test_words\nAlso: other.py\n"))
        self.assertIn("other.py", self.git("log", "-1", "--name-only", "--format=").split())
        self.assertNotIn("held changes from before the run", out)


class TheMovedBranch(Mine):
    """The default branch moved over a file the person has not committed: git refuses, and the step says what to do."""

    def test_the_merge_step_says_what_to_do_and_their_file_stays(self):
        out = self.built(self.to_build())
        for line in commands(out):
            self.shell(line)
        other = self.repo + "-other"
        self.git("worktree", "add", "-q", "--detach", other, "main")
        self.addCleanup(self.git, "worktree", "remove", "--force", other)
        write(other, "other.py", OWN + "Z = 3\n")
        self.git("commit", "-q", "-am", "someone else", repo=other)
        self.git("push", "-q", "origin", "HEAD:main", repo=other)
        write(self.repo, "other.py", OWN.replace("X = 1", "X = 10"))
        out = self.step(next_line(out))
        self.assertIn("If git refuses over files not committed, they commit or stash them", out)
        (line,) = commands(out)
        done = subprocess.run(["sh", "-c", line], cwd=self.repo, capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env})
        self.assertNotEqual(done.returncode, 0, "git refuses to merge over it")
        with open(os.path.join(self.repo, "other.py"), encoding="utf-8") as handle:
            self.assertIn("X = 10", handle.read())


class MadeDuringTheRun(Mine):
    """What appears while the loop works."""

    def test_an_unnamed_file_stays_out_and_is_said_before_the_commit_and_at_the_end(self):
        out = self.to_build()
        write(self.repo, "todo-private.txt", "secret plans\n")
        write(self.repo, "other.py", OWN.replace("Y = 2", "Y = 3"))
        self.build(out)
        out = self.step(next_line(out))
        self.assertIn("Left out, because nobody named them: other.py, todo-private.txt.", out)
        self.assertIn("add `Also: ...` to shown.md", out)
        out = self.finish(self.step(next_line(out)))
        self.assertEqual(self.committed(), ["slug.py", "tests/test_slug.py"])
        self.assertIn("2 changed files are not in this change, because nobody named them: "
                      "other.py, todo-private.txt", out)

    def test_a_file_the_builder_names_under_also_is_in_the_change(self):
        out = self.to_build()
        write(self.repo, "helper.py", "H = 1\n")
        out = self.finish(self.built(out, shown="P1: tests/test_slug.py::test_words\nAlso: helper.py\n"))
        self.assertEqual(self.committed(), ["helper.py", "slug.py", "tests/test_slug.py"])

    def test_the_builder_is_asked_for_that_line(self):
        out = self.to_build()
        with open(re.search(r"[^\s\"']+/build\.md", out).group(0), encoding="utf-8") as handle:
            self.assertIn("Also: FILE, FILE", handle.read())


class TheCommitLine(Mine):
    """The line that commits works from any folder and with deletions already staged."""

    def run_from(self, folder, out):
        """Run what a step says from a folder of the project; return the next step."""
        for line in commands(out):
            done = subprocess.run(["sh", "-c", line], cwd=folder, capture_output=True, text=True, check=False,
                                  env={**os.environ, **self.env})
            self.assertEqual(done.returncode, 0, f"{line}\n{done.stdout}{done.stderr}")
        return self.step(next_line(out))

    def test_from_a_subfolder(self):
        out = self.built(self.to_build())
        out = self.run_from(os.path.join(self.repo, "tests"), out)
        self.assertIn("git push", out)

    def test_after_git_rm_and_git_mv_of_the_runs_own_files(self):
        out = self.to_build(NAMED + ", gone.py, old.py, moved.py")
        self.git("rm", "-q", "gone.py")
        self.git("mv", "old.py", "moved.py")
        out = self.finish(self.built(out))
        self.assertEqual(self.committed(), ["gone.py", "moved.py", "old.py", "slug.py", "tests/test_slug.py"])


def load_tests(loader, tests, pattern):
    """Run this module's cases only, not the fixture they stand on."""
    cases = (TheirWork, TheMovedBranch, MadeDuringTheRun, TheCommitLine)
    return unittest.TestSuite([loader.loadTestsFromTestCase(case) for case in cases])


if __name__ == "__main__":
    unittest.main()
