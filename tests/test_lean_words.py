"""What a lean run says when a step it printed did not take: a commit that a hook of the project refuses."""
import os
import unittest

from helpers import write
from lean_walk import LeanWalk, commands, next_line

UNMADE = "The commit didn't happen"
OVER = "The run is over."


class Refusing(LeanWalk):
    """A project whose pre-commit hook refuses until the person has acted."""

    def setUp(self):
        super().setUp()
        self.hook_file = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        write(self.repo, ".git/hooks/pre-commit", "#!/bin/sh\necho 'ticket number missing' >&2\nexit 1\n")
        os.chmod(self.hook_file, 0o755)

    def to_commit(self):
        """Walk to the step that orders the commit."""
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return self.step(next_line(out))

    def tried(self, out):
        """Run the step's commit line, which the hook refuses; return the next step."""
        (line,) = commands(out)
        self.assertIn("ticket number missing", self.shell(line, code=1))
        return self.step(next_line(out))

    def test_a_refused_commit_is_said_with_what_to_do_and_stops_after_three(self):
        first = self.to_commit()
        self.assertNotIn(UNMADE, first)
        once = self.tried(first)
        self.assertIn(UNMADE, once)
        self.assertIn("Never --no-verify", once)
        self.assertEqual(commands(once), commands(first))
        twice = self.tried(once)
        self.assertEqual(twice, once)
        stopped = self.tried(twice)
        self.assertIn(UNMADE, stopped)
        self.assertIn("tell the person", stopped)
        self.assertEqual(commands(stopped), [])
        self.assertTrue(next_line(stopped).startswith("nothing"), stopped)
        os.remove(self.hook_file)  # the person acted: the run's name brings the line back
        again = self.step(self.first())
        self.assertEqual(commands(again), commands(first))
        self.assertIn(OVER, self.finish(again))

    def test_a_step_resumed_before_its_line_ran_is_the_same_step(self):
        first = self.to_commit()
        self.assertEqual(self.step(self.first()), first)
        self.assertEqual(self.step(self.first()), first)

    def test_a_commit_that_works_after_one_refusal_goes_on(self):
        out = self.tried(self.to_commit())
        os.remove(self.hook_file)
        out = self.finish(out)
        self.assertIn(OVER, out)
        self.assertNotIn(UNMADE, out)


def load_tests(loader, tests, pattern):
    """Run this module's cases, not the fixtures they stand on."""
    return loader.loadTestsFromTestCase(Refusing)


if __name__ == "__main__":
    unittest.main()
