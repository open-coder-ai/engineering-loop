"""What a step has the person told reaches them: looked for in the session's transcript, held for at most twice, and at
the top of the last message when it was never said. And the last message's own words."""
import json
import os
import sys
import unittest

import lean_end_data as data
from helpers import SCRIPTS, write
from lean_end_case import LeanCase
from lean_walk import LeanWalk, next_line

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_end_who  # noqa: E402
import lean_points_text  # noqa: E402
import lean_told  # noqa: E402
import onboard_card  # noqa: E402

UNTOLD = "Not said to you before this message:"
WAITING = "Waiting: the person has not read this yet"


class Walked(LeanWalk):
    """A run whose session keeps a transcript as Claude Code does."""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.env["CLAUDE_CONFIG_DIR"], "projects", "p", "walk.jsonl")
        os.makedirs(os.path.dirname(self.log))
        self.called()

    def entry(self, *parts, **more):
        """Add one answer of the lead to the transcript."""
        with open(self.log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "assistant", "message": {"model": "m", "content": list(parts)}, **more}) + "\n")

    def called(self, command="python3 lean_step.py next slug"):
        """Only a tool call, which is all the lead wrote in the runs this is from."""
        self.entry({"type": "tool_use", "name": "Bash", "input": {"command": command}})

    def say(self, text, **more):
        """A message to the person."""
        self.entry({"type": "text", "text": text}, **more)

    def to_build(self):
        """Go to the step that prints the lines of the run."""
        out = self.step(self.first())
        self.points(out)
        return self.step(next_line(out))

    def lines(self, out):
        """Return the lines a step has the person told."""
        return [row[4:] for row in out.splitlines() if row.startswith("  - ")]


class Told(Walked):
    """The lines before the work."""

    def test_with_only_tool_calls_the_run_waits_twice_and_the_end_opens_with_them(self):
        out = self.to_build()
        lines = self.lines(out)
        self.assertEqual(len(lines), 4, out)
        self.build(out)
        for _ in range(2):
            self.called("cat x; echo " + " ".join(lines).replace('"', ""))  # words in a command reach nobody
            out = self.step(next_line(out), code=1)
            self.assertTrue(out.startswith(WAITING), out)
            self.assertEqual(self.lines(out), lines)
            self.assertTrue(next_line(out).endswith("next slug"))
        self.called()
        out = self.step(next_line(out))
        self.assertNotIn(WAITING, out)
        out = self.finish(out)
        message = out.split("as it is:\n\n")[1]
        self.assertTrue(message.startswith(UNTOLD), message)
        self.assertIn("Branch: `loop/slug`; your `main` branch stays as it is.", message)
        self.assertEqual(self.says(message.split("\nNEXT:")[0]), "")

    def test_said_in_any_order_or_shorter_the_run_goes_on_and_the_end_says_nothing_of_it(self):
        out = self.to_build()
        self.build(out)
        self.say("Before I start: my notes are in `.engineering-loop/`, or " + " / ".join(
            line.replace("`", "**").split(" To change")[0] for line in reversed(self.lines(out))))
        out = self.step(next_line(out))
        self.assertNotIn(WAITING, out)
        self.assertNotIn(UNTOLD, self.finish(out))

    def test_what_a_helper_said_is_not_said_to_the_person(self):
        out = self.to_build()
        self.build(out)
        self.say("\n".join(self.lines(out)), isSidechain=True)
        self.assertIn(WAITING, self.step(next_line(out), code=1))

    def test_the_same_words_before_the_step_do_not_count(self):
        self.say("Branch: loop/slug; your main branch stays as it is.")
        out = self.to_build()
        self.build(out)
        self.assertIn("Branch: `loop/slug`", self.step(next_line(out), code=1))

    def test_a_commit_the_branch_was_cut_without_is_told_first(self):
        self.git("checkout", "-q", "-b", "loop/first")
        write(self.repo, "first.py", "x = 1\n")
        self.commit("first run's work")
        out = self.step(self.first())
        self.assertIn("Your 1 commit on loop/first is not in it.", out)
        self.points(out)
        self.called()
        out = self.step(next_line(out), code=1)
        self.assertIn("  - Your 1 commit on loop/first is not in this run's branch loop/slug.", out)
        self.say("Your 1 commit on loop/first is not in this run's branch.")
        self.assertIn("point(s) read", self.step(next_line(out)))

    def test_without_a_transcript_nothing_waits_and_the_end_holds_them(self):
        os.remove(self.log)
        out = self.to_build()
        self.build(out)
        out = self.step(next_line(out))
        self.assertNotIn(WAITING, out)
        self.assertIn(UNTOLD, self.finish(out))


class Assumed(LeanWalk):
    """What the builder settled by itself."""

    def test_it_is_asked_for_in_one_line_and_shown(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out, shown="P1: tests/test_slug.py::test_words\nAssumed: symbols are taken out: \"C++\" becomes \"c\"\n"
                              "Assumed: none\n")
        said = self.finish(self.step(next_line(out)))
        self.assertIn('- Assumed: Symbols are taken out: "C++" becomes "c".', said)
        self.assertEqual(said.count("- Assumed:"), 1)

    def test_none_says_nothing(self):
        self.assertEqual(lean_points_text.assumed_by_builder("P1: a::b\nAssumed: none.\nassumed: x\n"), ["x"])


class Words(LeanCase):
    """The end's sentences."""

    def last(self, **facts):
        """Return the last words on made facts."""
        self.record["facts"] = data.facts(**facts)
        return lean_end.last_words(self.ctx, "not-run")

    def test_one_commit_is_one(self):
        self.change()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "one")
        self.assertIn("The commit is on branch", self.last())
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.assertIn("The 2 commits are on branch", self.last())

    def test_every_sentence_is_whole(self):
        said = self.last(lint={"state": "not-run", "why": "the project has no lint command"},
                         old_tests={"state": "not-run", "why": "nothing collects tests here"})
        self.assertIn("The lint check was not run. The project has no lint command.", said)
        self.assertIn("not run. Nothing collects tests here.", said)
        for row in said.splitlines():
            self.assertNotRegex(row, r"\. [a-z]", row)

    def test_a_point_that_ends_with_a_stop_has_one_colon_and_no_stop(self):
        points = [{**data.point(1), "text": 'Make "Hello World" give "hello_world".'}]
        self.assertIn('give "hello_world": done, shown by', self.last(points=points))

    def test_the_readers_notes_are_shown_and_not_counted(self):
        rows = [{"level": "NOTE", "file": "a.py", "line": n, "says": f"note {n}", "input": ""} for n in range(1, 6)]
        (said,) = lean_end_who.reader_lines({"state": "read", "rows": rows, "looks": 1})
        self.assertIn("Noted: a.py:1 note 1; a.py:2 note 2; a.py:3 note 3; and 2 more.", said)

    def test_who_built_means_something_to_a_person(self):
        for choice in (data.SMALL, data.MIDDLE):
            (line, *_) = lean_end_who.builder_lines(data.DONE, choice)
            self.assertNotIn("middle model", line)
            self.assertRegex(line, "small task|not a small one")

    def test_the_card_promises_no_builder_a_small_task_does_not_get(self):
        line = onboard_card.table()["helpers"]
        self.assertIn("myself", line)
        self.assertIn("second reader", line)


class Titled(LeanCase):
    """A commit's subject made from the request makes sense alone."""

    def test_what_real_requests_gave(self):
        for request, want in (
                ("Use case: column totals. Add a --top option that prints the biggest rows.", "Column totals"),
                ("I'd like\nto ask for just the top few. Add --top N.", "Ask for just the top few"),
                ("I want you to add a dark mode.", "Add a dark mode"),
                ("Can you please fix the crash on empty files?", "Fix the crash on empty files"),
                ("We need to be able to sort by date.", "Sort by date"),
                ("We need a dark mode.", "A dark mode"),
                ("and then the rest", "Since date"),
                ("Please.", "Since date")):
            with self.subTest(request):
                self.points(request)
                self.assertEqual(lean_end.title(self.ctx), want)


class Matching(unittest.TestCase):
    """How a line is found in what was said."""

    def test_enough_of_its_words_in_one_message(self):
        line = "Tests: new ones for the request, then `npm test`, in a clean copy."
        self.assertTrue(lean_told.passed_on(line, ["I'll write new tests for the request, then run npm test in a clean copy"]))
        self.assertFalse(lean_told.passed_on(line, ["I start now.", "The tests are green."]))
        self.assertFalse(lean_told.passed_on(line, []))


if __name__ == "__main__":
    unittest.main()
