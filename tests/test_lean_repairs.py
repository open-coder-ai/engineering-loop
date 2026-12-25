"""What a fresh reader and the first runs with a real model found: a heading and an open fence in a request, the
title, the commit step's words, a commit with a message of its own, a person's words in the pull request, and what
is said or checked again after the end."""
import json
import os
import shlex
import unittest

from helpers import SCRIPTS, write  # noqa: F401  (SCRIPTS puts the plugin's scripts on the path)
from lean_end_case import LeanCase
from lean_walk import BROKEN_OLD, CODE, TEST, LeanWalk, commands, named, next_line

import lean_end
import lean_points

HYPHEN = "Make slugify join the words with a hyphen."
LONG = ("Make slugify join the words with a hyphen, keep the letters in lower case, and document the change so "
        "that users see it.")


class Asked(unittest.TestCase):
    """demands()."""

    def test_a_heading_that_asks_counts(self):
        said = lean_points.demands("# Add dark mode\n\nThe settings page is too bright at night.")
        self.assertIn("Add dark mode", said)

    def test_a_heading_a_sentence_below_repeats_is_not_asked_twice(self):
        said = lean_points.demands("# Add dark mode\n\nPlease add a dark mode to the settings page.")
        self.assertEqual(said, ["Please add a dark mode to the settings page."])

    def test_the_names_of_an_issues_sections_ask_nothing(self):
        text = ("## Description\n\nAdd a dark mode.\n\n## Steps to reproduce\n\n## Expected behaviour\n\n"
                "### Acceptance criteria\n\n## Additional context\n\n## What happened?\n")
        self.assertEqual(lean_points.demands(text), ["Add a dark mode."])

    def test_an_unclosed_fence_hides_nothing(self):
        said = lean_points.demands("Fix the export.\n\n```\nsome output\n\nAlso add a date filter.")
        self.assertIn("Also add a date filter.", " ".join(said))

    def test_a_closed_fence_is_still_left_out(self):
        said = lean_points.demands("Fix the export.\n\n```\nrm the database\n```\n\nAdd a date filter.")
        self.assertEqual(said, ["Fix the export.", "Add a date filter."])


class Titled(LeanCase):
    """title()."""

    def title(self, request, background=()):
        self.points(request)
        self.record["points"] = {**(self.record.get("points") or {}), "background": list(background)}
        return lean_end.title(self.ctx)

    def test_request_lines_from_the_days(self):
        for request, want in (
                (f"{HYPHEN} Thanks!", HYPHEN[:-1]),
                (f"{HYPHEN} Do not open a pull request.", HYPHEN[:-1]),
                ("Add a test that slugify lower-cases the words.", "Add a test that slugify lower-cases the words"),
                ("How does slugify treat spaces?", "How does slugify treat spaces"),
                ("hyphenate slugify please", "hyphenate slugify please"),
                ("also handle leading spaces", "also handle leading spaces")):
            with self.subTest(request):
                self.assertEqual(self.title(request), want)

    def test_a_long_first_sentence_is_cut_at_a_joint_without_dots(self):
        self.assertEqual(self.title(LONG), "Make slugify join the words with a hyphen")
        said = self.title("Refuse an empty text with a ValueError naming the field that was empty for the caller")
        self.assertNotIn("...", said)
        self.assertLessEqual(len(said), 65)
        self.assertTrue("Refuse an empty text with a ValueError naming the field".startswith(said), said)

    def test_a_name_is_not_cut_in_two(self):
        said = self.title("Rename the menu entry that opens the report to Search and Replace in all views")
        self.assertNotRegex(said, r"Search$|Search and$")

    def test_a_value_is_never_changed(self):
        said = self.title("Reject -$5.00 as an amount. The form must say why.")
        self.assertNotIn("5.00", said.replace("-$5.00", ""))
        self.assertEqual(said, "The form must say why")

    def test_a_contraction_keeps_its_not(self):
        self.assertEqual(self.title("Don't crash on an empty file."), "Don’t crash on an empty file")

    def test_a_limit_sentence_gives_no_title(self):
        self.assertEqual(self.title("Do not open a pull request. Add a date filter."), "Add a date filter")

    def test_a_background_sentence_gives_no_title(self):
        story = "Our users have asked for this since spring."
        self.assertEqual(self.title(f"{story} Add a date filter.", [story]), "Add a date filter")


class AfterTheEnd(LeanWalk):
    """A pull request that is open, and calls made after the end."""

    def built(self, **how):
        """Walk to the step that orders the commit, then run each printed line until one is left or none."""
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out, **how)
        out = self.step(next_line(out))
        for _ in range(6):
            if "A check failed" in out or next_line(out).startswith("nothing") or not commands(out) and "Reader: " not in out:
                break
            out = self.follow(out)
        return out

    def with_ci(self):
        write(self.repo, ".github/workflows/ci.yml", "on: push\n")
        self.commit("ci")
        self.git("push", "-q", "origin", "main")
        self.checks("fail")
        out = self.built()
        self.assertIn("A check failed (repair 1 of 3)", out)
        return out

    def checks(self, bucket):
        write(self.env["ENGINEERING_LOOP_HOME"], "checks", json.dumps([{"name": "t", "bucket": bucket}]))

    def held(self):
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], f"pr-{os.path.basename(self.repo)}.json")

    def body(self):
        with open(self.held(), encoding="utf-8") as handle:
            return json.load(handle)["body"]

    def add_words(self, words):
        with open(self.held(), encoding="utf-8") as handle:
            pull = json.load(handle)
        pull["body"] += words
        write(self.env["ENGINEERING_LOOP_HOME"], os.path.basename(self.held()), json.dumps(pull))

    def repaired(self, out, code):
        """Do the repair and walk to the run's end."""
        write(self.repo, "slug.py", code)
        for _ in range(12):
            out = self.step(next_line(out))
            if next_line(out).startswith("nothing"):
                return out
            if "shown.md" in out:
                self.put(named(out, "shown.md") or os.path.join(self.spec(), ".run", "shown.md"),
                         "P1: tests/test_slug.py::test_words\n" + "\n" * len(self.wrote))
            for line in commands(out):
                self.shell(line)
        self.fail(out)

    def test_a_persons_words_in_the_pull_request_stay(self):
        out = self.with_ci()
        before = self.body()
        self.add_words("\nREVIEWER NOTE: needs a database migration first.\n")
        self.checks("pass")
        self.repaired(out, CODE + "# repaired\n")
        self.assertIn("REVIEWER NOTE: needs a database migration first.", self.body())
        self.assertEqual(self.body().count("<!-- checked result "), 1)
        self.assertNotEqual(self.body().split("\n", 1)[0], before.split("\n", 1)[0], "the block is the new one")

    def test_an_open_pull_request_is_not_said_to_be_none(self):
        last = self.repaired(self.with_ci(), BROKEN_OLD)
        self.assertNotIn("No pull request was opened", last)
        self.assertIn("pull/7 is still open and was not updated", last)

    def test_asking_again_after_an_install_checks_again(self):
        write(self.repo, "requirements.txt", "leanrepairdep\n")
        self.commit("declare a dependency")
        self.git("push", "-q", "origin", "main")
        last = self.built(code="import leanrepairdep\n" + CODE)
        self.assertIn("leanrepairdep is not installed", last)
        deps = self.env["ENGINEERING_LOOP_HOME"] + "-deps"
        write(deps, "leanrepairdep.py", "")  # the person installs it
        self.addCleanup(os.remove, os.path.join(deps, "leanrepairdep.py"))
        self.env["PYTHONPATH"] = deps
        out = self.step(self.first())
        self.assertNotIn("not installed", out)

    def test_asking_again_with_nothing_installed_says_it_again_and_ends(self):
        write(self.repo, "requirements.txt", "leanrepairdep\n")
        self.commit("declare a dependency")
        self.git("push", "-q", "origin", "main")
        self.built(code="import leanrepairdep\n" + CODE)
        for _ in range(2):
            out = self.step(self.first())
            for _ in range(4):
                if next_line(out).startswith("nothing"):
                    break
                out = self.follow(out)
            self.assertIn("leanrepairdep is not installed", out)

    def state(self, state):
        """Merge or close the pull request by hand."""
        with open(self.held(), encoding="utf-8") as handle:
            pull = json.load(handle)
        with open(self.held(), "w", encoding="utf-8") as handle:
            json.dump({**pull, "state": state}, handle)

    def finished(self):
        out = self.with_ci()
        self.checks("pass")
        self.assertIn("The run is over", self.finish(self.step(next_line(out))))

    def test_after_a_new_wish_the_title_names_the_new_behaviour(self):
        self.with_ci()
        self.checks("pass")
        out = self.step(self.first("--wish"))
        said = "Make slugify join the words with a hyphen. Thanks!\nUse an underscore, not a hyphen."
        self.put(named(out, "points.md"), f"Request:\n{said}\nP1: slugify joins the words with an underscore, not "
                 "a hyphen\nFiles: slug.py, tests/test_slug.py\nTouches: none\nAssumed: none\n")
        out = self.step(next_line(out))
        write(self.repo, "slug.py", CODE.replace("'-'", "'_'"))
        write(self.repo, "tests/test_slug.py", TEST.replace("'a-b'", "'a_b'"))
        self.put(named(out, "shown.md"), "P1: tests/test_slug.py::test_words\n")
        out = self.step(next_line(out))
        for _ in range(8):
            if next_line(out).startswith("nothing"):
                break
            out = self.follow(out)
        (edit,) = [line for line in self.typed if line.startswith("gh pr edit")]
        self.assertIn("--title 'feat: Use an underscore, not a hyphen'", edit)

    def test_a_finished_run_whose_pull_request_was_closed_takes_a_new_wish(self):
        self.finished()
        self.state("CLOSED")
        out = self.step(self.first("--wish"))
        self.assertNotIn("This run is over", out)
        self.assertIsNotNone(named(out, "points.md"))

    def test_a_finished_run_whose_pull_request_was_merged_takes_none(self):
        self.finished()
        self.state("MERGED")
        self.assertIn("This run is over", self.step(self.first("--wish"), code=1))

    def test_a_repair_that_changes_nothing_ends_for_the_person(self):
        first = self.with_ci()
        out = self.step(next_line(first))
        self.assertEqual(out, first, "a call before the repair says the same step")
        out = self.step(next_line(out))
        self.assertIn("The run is over", out)
        self.assertIn("still fail", out)


class Committing(LeanWalk):
    """The commit step."""

    def to_commit(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return self.read_step(self.step(next_line(out)))

    def test_the_step_says_to_add_nothing_to_the_message(self):
        out = self.to_commit()
        self.assertIn("add nothing to the message, no trailers", out)
        self.assertEqual(len(commands(out)), 1)

    def test_the_runs_commit_with_its_own_message_is_not_asked_about(self):
        out = self.to_commit()
        (line,) = commands(out)
        start, rest = line.split(" commit -s -m ", 1)
        files = rest[rest.index(" -- "):]
        self.shell(f"{start} commit -s -m {shlex.quote('slugify: hyphens')} -m 'Co-Authored-By: A'{files}")
        self.assertNotIn("Also on this branch", self.step(next_line(out)))

    def test_a_persons_commit_of_other_files_is_still_named(self):
        out = self.to_commit()
        with open(os.path.join(self.repo, "rate.py"), "w", encoding="utf-8") as handle:
            handle.write("RATE = 2\n")
        self.git("add", "rate.py")
        self.git("commit", "-q", "-m", "wip: rate", "--", "rate.py")
        for line in commands(out):
            self.shell(line)
        out = self.read_step(self.step(next_line(out)))
        self.assertIn("wip: rate", out)
        self.assertEqual(commands(out), [], "the question by itself")
        self.assertIn("git branch", out)
        out = self.step(next_line(out))
        self.assertEqual([line.split()[:2] for line in commands(out)], [["git", "push"]])


def load_tests(loader, tests, pattern):
    """Run this module's cases, not the fixtures they stand on."""
    return unittest.TestSuite(loader.loadTestsFromTestCase(case) for case in (Asked, Titled, AfterTheEnd, Committing))


if __name__ == "__main__":
    unittest.main()
