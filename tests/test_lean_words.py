"""What a lean run says around its end: a refused commit, a person's own commit, a pull request a person has
merged or closed, and a run that changed nothing."""
import json
import os
import unittest

from helpers import write
from lean_walk import LeanWalk, commands, named, next_line

UNMADE = "The commit didn't happen"
OVER = "The run is over."


class Refusing(LeanWalk):
    """A project whose pre-commit hook refuses until the person has acted."""

    def setUp(self):
        super().setUp()
        self.hook_file = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        write(self.repo, ".git/hooks/pre-commit", "#!/bin/sh\necho 'ticket number missing' >&2\nexit 1\n")
        os.chmod(self.hook_file, 0o700)

    def to_commit(self):
        """Walk to the step that orders the commit."""
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return self.read_step(self.step(next_line(out)))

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
        self.assertNotIn("no-verify", once)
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


class Ending(LeanWalk):
    """What a person does beside the run, between two of its steps."""

    def to_end(self):
        """Walk to the step that orders the commit."""
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return self.read_step(self.step(next_line(out)))

    def opened(self):
        """Walk until the pull request's line has run; return the step that printed it."""
        out = self.follow(self.follow(self.to_end()))  # commit, push
        for line in commands(out):
            self.shell(line)
        return out

    def held(self):
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], f"pr-{os.path.basename(self.repo)}.json")

    def person(self, state):
        """Merge or close the pull request by hand."""
        with open(self.held(), encoding="utf-8") as handle:
            pull = json.load(handle)
        write(self.env["ENGINEERING_LOOP_HOME"], os.path.basename(self.held()), json.dumps({**pull, "state": state}))

    def test_a_merged_pull_request_ends_the_run_and_nothing_is_pushed_again(self):
        following = next_line(self.opened())
        self.person("MERGED")
        self.git("push", "-q", "origin", "--delete", "loop/slug")
        for line in (following, self.first()):
            out = self.step(line)
            self.assertIn("#7 was merged", out)
            self.assertEqual(commands(out), [])
            self.assertTrue(next_line(out).startswith("nothing"), out)
        self.assertEqual(self.git("ls-remote", "--heads", "origin", "loop/slug"), "")

    def test_a_pull_request_merged_after_the_run_saw_it_is_known_by_its_number(self):
        self.assertIn(OVER, self.finish(self.step(next_line(self.opened()))))
        self.person("MERGED")
        self.assertIn("#7 was merged", self.step(self.first()))

    def test_a_closed_pull_request_stops_the_run_until_a_new_wish(self):
        following = next_line(self.opened())
        self.person("CLOSED")
        for line in (following, self.first()):
            out = self.step(line)
            self.assertIn("#7 was closed", out)
            self.assertIn("say if you want a new pull request", out)
            self.assertEqual(commands(out), [])
            self.assertIn("--wish", next_line(out))
        out = self.step(self.first("--wish"))
        said = "Make slugify join the words with a hyphen. Thanks!\nOpen a new pull request."
        self.put(named(out, "points.md"), f"Request:\n{said}\nP1: slugify joins the words with a hyphen\n"
                 "P2: Open a new pull request.\nFiles: slug.py, tests/test_slug.py\nTouches: none\nAssumed: none\n")
        out = self.step(next_line(out))
        self.put(named(out, "shown.md"), "P1: tests/test_slug.py::test_words\nP2: no test: the pull request\n")
        out = self.step(next_line(out))
        for _ in range(4):
            if any(line.startswith("gh pr create") for line in commands(out)):
                break
            out = self.follow(out)
        out = self.follow(out)
        with open(self.held(), encoding="utf-8") as handle:
            self.assertIn("Pull request #7 of this run was closed before.", json.load(handle)["body"])
        self.assertIn(OVER, self.finish(out))

    def wished(self, sentence, limit):
        """Give a new wish that only sets a limit; walk to the run's last step, which orders no new pull request."""
        out = self.step(self.first("--wish"))
        said = f"Make slugify join the words with a hyphen. Thanks!\n{sentence}"
        self.put(named(out, "points.md"), f"Request:\n{said}\nP1: slugify joins the words with a hyphen\n"
                 f"Files: slug.py, tests/test_slug.py\nTouches: none\nLimits: {limit}\nAssumed: none\n")
        out = self.step(next_line(out))
        self.put(named(out, "shown.md"), "P1: tests/test_slug.py::test_words\n")
        out = self.step(next_line(out))
        for _ in range(4):
            self.assertFalse([line for line in commands(out) if line.startswith("gh pr create")], out)
            if next_line(out).startswith("nothing"):
                return out
            out = self.follow(out)
        self.fail(out)

    def test_a_merge_no_call_had_seen_is_known_under_a_limit(self):
        self.opened()
        self.person("MERGED")
        self.git("push", "-q", "origin", "--delete", "loop/slug")
        out = self.wished("Do not push.", "no push")
        self.assertIn("#7 was merged", out)
        self.assertEqual(self.git("ls-remote", "--heads", "origin", "loop/slug"), "")

    def test_a_closed_pull_request_and_a_wish_with_a_limit_open_no_new_one(self):
        following = next_line(self.opened())
        self.person("CLOSED")
        self.assertIn("#7 was closed", self.step(following))
        out = self.wished("Do not open a pull request.", "no pull request")
        self.assertIn("No pull request, as you asked", out)

    def test_a_commit_of_the_persons_own_is_named_before_the_push(self):
        out = self.to_end()
        for line in commands(out):
            self.shell(line)
        write(self.repo, "rate.py", "RATE = 2\n")
        self.git("add", "rate.py")
        self.git("commit", "-q", "-m", "wip: my own rate experiment")
        out = self.read_step(self.step(next_line(out)))
        self.assertIn("wip: my own rate experiment", out)
        self.assertIn("ask the person whether it goes along", out)
        self.assertNotIn("Make slugify", out.split("Also on this branch")[1].split("\n")[0])
        self.assertEqual(commands(out), [], "the question by itself")
        self.assertTrue(commands(self.step(next_line(out)))[0].startswith("git push"), "after the yes")

    def test_the_runs_own_commit_is_not_named(self):
        out = self.follow(self.to_end())
        self.assertNotIn("Also on this branch", out)

    def test_a_run_that_changed_nothing_is_over_with_no_pull_request(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.put(named(out, "shown.md"), "P1: not done: it was a question\n")
        out = self.step(next_line(out))
        for _ in range(6):
            if next_line(out).startswith("nothing"):
                break
            if shown := named(out, "shown.md"):  # a fix step: the builder answers the same
                self.put(shown, "P1: not done: it was a question\n")
                out = self.step(next_line(out))
            else:
                out = self.follow(out)
        self.assertIn("Nothing was changed, so there is no pull request.", out)
        self.assertEqual(commands(out), [])
        self.assertTrue(next_line(out).startswith("nothing"), out)


def load_tests(loader, tests, pattern):
    """Run this module's cases, not the fixtures they stand on."""
    return unittest.TestSuite(loader.loadTestsFromTestCase(case) for case in (Refusing, Ending))


if __name__ == "__main__":
    unittest.main()
