"""A shallow clone, as cloud sessions and CI have: the copy is made from it, and a missing base is said in one line."""
import contextlib
import io
import os
import pathlib
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import CHANGE, Project, git, lean_facts, write
from lean_walk import LeanWalk, next_line

import loop_paths
import suite_clone


def shallow_of(case, repo):
    """Return a --depth 1 clone of a repository, over a real transport."""
    folder = tempfile.mkdtemp(prefix="lean-shallow-")
    case.addCleanup(loop_paths.rmtree, folder, ignore_errors=True)
    clone = os.path.join(folder, os.path.basename(repo))
    subprocess.run(["git", "clone", "-q", "--depth", "1", pathlib.Path(repo).as_uri(), clone], check=True)
    return clone


class Shallow(unittest.TestCase):
    """The facts of a shallow clone are those of a whole one."""

    def sample(self):
        """Return (the sample moved into a shallow clone, the first commit, which the clone does not have)."""
        project = Project(self, change={})
        first = git(project.repo, "rev-parse", "HEAD")
        write(project.repo, {"other.py": "x = 1\n"})
        git(project.repo, "add", "-A")
        git(project.repo, "commit", "-qm", "two")
        project.repo = project.ctx.repo = shallow_of(self, project.repo)
        project.ctx.base = git(project.repo, "rev-parse", "HEAD")
        write(project.repo, CHANGE)
        return project, first

    def test_the_facts_are_taken(self):
        facts = self.sample()[0].take()
        self.assertEqual((facts["old_tests"]["state"], facts["points"][0]["state"]), ("pass", "shown"), facts)

    def test_a_base_that_is_not_there_is_one_line_with_the_command(self):
        project, first = self.sample()
        project.ctx.base = first
        said = io.StringIO()
        with contextlib.redirect_stderr(said), self.assertRaises(SystemExit) as stopped:
            project.take()
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(len(said.getvalue().strip().splitlines()), 1, said.getvalue())
        self.assertIn("git fetch --unshallow origin", said.getvalue())

    def test_the_shared_checkout_takes_a_commit_no_branch_holds(self):
        project = self.sample()[0]
        loose = git(project.repo, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "loose")
        with tempfile.TemporaryDirectory() as folder:
            tree = suite_clone.checkout(project.repo, folder, loose)
            self.assertEqual(git(tree, "rev-parse", "HEAD"), loose)


class ShallowWalk(LeanWalk):
    """A run in a shallow clone, from the first line to the step that opens the pull request (a single-branch clone:
    the branch gets no upstream git can name, so what the guard asks of the pull request line is not walked here)."""

    def setUp(self):
        super().setUp()
        origin = self.git("remote", "get-url", "origin")
        self.commit_more()
        clone = shallow_of(self, self.repo)
        self.repo = clone
        self.git("remote", "set-url", "origin", origin)
        for name, value in (("user.name", "Pat"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
            self.git("config", name, value)
        self.git("fetch", "-q", "--depth", "1", "origin", "main")

    def commit_more(self):
        """Give the history a second commit, so that a shallow clone lacks one."""
        with open(os.path.join(self.repo, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        self.git("add", "notes.txt")
        self.git("commit", "-qm", "notes")
        self.git("push", "-q", "origin", "main")

    def test_the_check_runs_the_commit_is_made_and_the_push_is_seen(self):
        self.assertEqual(self.git("rev-parse", "--is-shallow-repository").strip(), "true")
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        out = self.read_step(self.step(next_line(out)))
        self.assertIn("not committed yet", out)
        out = self.follow(out)
        self.assertIn("DO: git push -u origin loop/slug", out)
        self.assertIn("DO: gh pr create", self.follow(out), "the push is seen, not asked for again")


if __name__ == "__main__":
    unittest.main()
