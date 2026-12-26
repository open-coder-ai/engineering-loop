"""What a run has to tell the person reaches them without the session's model: the gate's hook hands it out once, and
the last message holds it where the client may not have shown it. And the last message's own words."""
import json
import os
import sys
import unittest
from unittest import mock

import lean_end_data as data
from helpers import SCRIPTS, run_script, write
from lean_end_case import LeanCase
from lean_walk import POINTS, REQUEST, LeanWalk, named, next_line

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_end_who  # noqa: E402
import lean_points_text  # noqa: E402
import lean_said  # noqa: E402
import lean_told  # noqa: E402
import onboard_card  # noqa: E402

UNTOLD = "How this run was set up:"
SESSION = "7c1f0d2e-told"


class Walked(LeanWalk):
    """A run whose session keeps a transcript as Claude Code does."""

    def setUp(self):
        super().setUp()
        self.env.update(CLAUDE_CODE_SESSION_ID=SESSION, CLAUDE_CODE_ENTRYPOINT="cli")  # a terminal
        self.log = os.path.join(self.env["CLAUDE_CONFIG_DIR"], "projects", "p", SESSION + ".jsonl")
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

    def hook(self, script, payload, *args, folder=None):
        """Give a hook its event as this session's, and keep what it shows the person."""
        out = super().hook(script, {"session_id": SESSION, **payload}, *args, folder=folder)
        self.shown = [*getattr(self, "shown", []), *(json.loads(line)["systemMessage"] for line in out.splitlines()
                                                     if "Engineering loop:\\n" in line)]
        return out


BRANCH = "Branch: `loop/slug`; your `main` branch stays as it is."


class Told(Walked):
    """The lines before the work."""

    def test_in_a_terminal_the_hook_shows_them_once_and_the_end_says_nothing_of_it(self):
        out = self.to_build()
        self.assertNotIn("tell the person", out)
        self.assertEqual(self.shown, [])
        self.build(out)
        out = self.finish(self.step(next_line(out)))
        self.assertEqual(len(self.shown), 1, self.shown)
        self.assertRegex(self.shown[0], r"\AEngineering loop:\n- Branch: .*\n- Tests: new ones .*\n- My notes: \S+\n"
                                        r"- A small task: a helper .* builds it\.\n- To change this: edit `\S+`, or start .*\n\[build\] coder started .*\Z")
        self.assertEqual(self.shown[0].count("engineering-loop.md"), 1)
        self.assertNotIn(UNTOLD, out)

    def start(self, out, refused=False):
        """Start the helper a step orders, as far as its first hook; return what the hook printed."""
        prompt = out[out.index("RUN-LOG: "):].split("\nNEXT: ")[0]
        tool = {"subagent_type": "engineering-loop:coder-agent", "prompt": prompt, **({} if refused else {"model": "haiku"})}
        code, said, err = run_script("run_log_hook.py", "pre", env=self.env, cwd=self.repo, stdin=json.dumps(
            {"session_id": SESSION, "cwd": self.repo, "tool_name": "Agent", "tool_use_id": "b1", "tool_input": tool}))
        self.assertEqual(code, 2 if refused else 0, said + err)
        return said

    def order(self):
        """Walk to the build with a commit the branch does not hold; return the build step. Nothing was shown yet."""
        self.git("checkout", "-q", "-b", "loop/first")
        write(self.repo, "first.py", "x = 1\n")
        self.commit("first run's work")
        out = self.step(self.first())
        self.assertIn("Your 1 commit on loop/first is not in it.", out)
        self.assertNotIn("DO: tell the person", out)
        self.points(out)
        self.gate("ls")
        out = self.step(next_line(out))
        self.assertNotIn("tell the person", out)
        self.assertEqual(self.shown, [])
        return out

    def test_a_second_wish_in_one_project_gets_the_lines_of_its_own_run(self):
        out = self.to_build()
        self.build(out)
        self.finish(self.step(next_line(out)))
        out = self.step(self.first(name="again"))
        self.put(named(out, "points.md"), "Request:\nMake slugify drop the commas. Thanks!\n"
                 "P1: Make slugify drop the commas.\nFiles: slug.py, tests/test_slug.py\nTouches: none\nAssumed: none\n")
        self.gate("ls")
        out = self.step(next_line(out))
        self.gate("ls")
        self.assertEqual(len(self.shown), 2, self.shown)  # once for each run
        self.assertRegex(self.shown[1], r"\AEngineering loop:\n- Your 1 commit on loop/slug is not in this run's branch "
                                        r"loop/again\.\n- Branch: `loop/again`; .*\n- Tests: .*\n- My notes: .*\n")

    WHOLE = (r"\AEngineering loop:\n- Your 1 commit on loop/first is not in this run's branch loop/slug\.\n- Branch: .*\n"
             r"- Tests: .*\n- My notes: .*\n- .*builds it.*\n- To change this: .*")

    def test_a_helpers_start_brings_the_whole_block_before_its_own_line(self):
        out = self.order()
        said = json.loads(self.start(out))["systemMessage"]
        self.assertRegex(said, self.WHOLE + r"\n\[build\] coder started \(model haiku\)\Z")
        self.assertEqual(self.gate("ls"), "")  # once
        self.build(out)
        self.assertNotIn(UNTOLD, self.finish(self.step(next_line(out))))

    def test_a_build_by_the_session_itself_begins_with_the_whole_block(self):
        self.entry({"type": "text", "text": "x"}, message={"model": "claude-haiku-5-5", "content": []})
        out = self.order()
        self.assertIn("build it yourself", out)
        edit = {"hook_event_name": "PreToolUse", "tool_name": "Write",
                "tool_input": {"file_path": os.path.join(self.repo, "slug.py"), "content": "x = 1\n"}}
        said = json.loads(self.hook("loop_gate.py", edit, "hook"))["systemMessage"]
        self.assertRegex(said, self.WHOLE + r"\Z")
        self.assertIn("this session builds it itself", said)

    def test_a_refused_start_leaves_them_and_any_other_helper_brings_them(self):
        out = self.order()
        self.assertEqual(self.start(out, refused=True), "")
        code, said, err = run_script("run_log_hook.py", "pre", env=self.env, cwd=self.repo, stdin=json.dumps(
            {"session_id": SESSION, "cwd": self.repo, "tool_name": "Agent", "tool_input": {"prompt": "Look around."}}))
        self.assertEqual(code, 0, err)
        self.assertRegex(json.loads(said)["systemMessage"], self.WHOLE + r"\Z")

    def test_where_the_client_may_hide_it_the_end_holds_it_and_nothing_is_said_to_be_told(self):
        for client in ("claude-desktop", "claude-vscode", "remote", "sdk-cli", ""):
            with self.subTest(client):
                case = type(self)("to_build")
                case.setUp()
                try:
                    case.env["CLAUDE_CODE_ENTRYPOINT"] = client
                    out = case.to_build()
                    self.assertIn("DO: tell the person these lines", out)
                    case.build(out)
                    message = case.finish(case.step(next_line(out))).split("as it is:\n\n")[1]
                    self.assertTrue(message.startswith(UNTOLD), message)
                    self.assertIn(BRANCH, message)
                    self.assertNotRegex(message, "To change|builds it")  # over by then
                    self.assertEqual(len(case.shown), 1)
                    self.assertEqual(case.says(message.split("\nNEXT:")[0]), "")
                finally:
                    case.doCleanups()

    def test_said_by_the_lead_in_any_order_or_shorter_the_end_leaves_it_out(self):
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "remote"
        out = self.to_build()
        lines = [row[4:] for row in out.splitlines() if row.startswith("  - ")]
        self.assertEqual(len(lines), 5, out)
        self.build(out)
        self.say("Before I start: " + " / ".join(
            line.replace("`", "**") for line in reversed(lines[:4])))
        self.assertNotIn(UNTOLD, self.finish(self.step(next_line(out))))

    def test_a_command_a_helper_and_words_from_before_do_not_count_as_said(self):
        self.env["CLAUDE_CODE_ENTRYPOINT"] = "remote"
        self.say(BRANCH)
        out = self.to_build()
        self.called("echo " + BRANCH.replace("`", ""))
        self.say(BRANCH, isSidechain=True)
        self.build(out)
        self.assertIn("- " + BRANCH, self.finish(self.step(next_line(out))))

    def test_the_path_of_the_settings_file_is_whole(self):
        self.to_build()
        self.gate("ls")
        for line in self.shown[0].splitlines():
            if "engineering-loop.md" in line:
                self.assertIn(os.path.basename(self.project) + "/engineering-loop.md`", line)
        self.assertNotIn("`engineering-loop.md`", self.shown[0])

    def test_a_helpers_call_and_a_refused_one_hand_nothing_out(self):
        self.to_build()
        call = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}
        self.hook("loop_gate.py", {**call, "agent_id": "a1"}, "hook")
        self.assertEqual(self.shown, [])
        self.refused("git push origin main", "")
        self.assertEqual(self.shown, [])
        self.hook("loop_gate.py", {**call, "session_id": "another"}, "hook")
        self.assertEqual(self.shown, [])
        self.assertIn(BRANCH, json.loads(self.gate("ls"))["systemMessage"])
        self.assertEqual(self.gate("ls"), "")

    def test_a_fault_there_never_touches_the_verdict(self):
        self.to_build()
        folder = os.path.join(self.env["ENGINEERING_LOOP_HOME"], lean_said.FOLDER)
        for name in os.listdir(folder):
            write(folder, name, "[not json")
        self.assertEqual(self.gate("ls"), "")
        self.refused("git push origin main", "")

    def test_after_the_setup_card_its_lines_are_not_said_again(self):
        with mock.patch.dict(os.environ, self.env):
            lean_said.card_seen(self.repo)
        self.to_build()
        self.gate("ls")
        self.assertNotIn("Branch:", self.shown[0])
        self.assertIn("A small task", self.shown[0])
        with mock.patch.dict(os.environ, self.env):
            self.assertTrue(lean_said.after_card(self.repo, "slug"))  # the same step printed again
            self.assertFalse(lean_said.after_card(self.repo, "second"))  # a later run says its own branch
            self.assertFalse(lean_said.after_card(self.specs, "slug"))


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

    def test_only_what_the_builder_says_at_its_end_counts_each_once_and_three_at_most(self):
        out = self.step(self.first())
        sheet = POINTS.format(request=REQUEST, touches="none")
        self.put(named(out, "points.md"), sheet.replace("Assumed: none", "Assumed: symbols are kept"))
        out = self.step(next_line(out))
        self.build(out, shown="P1: tests/test_slug.py::test_words\nAssumed: symbols go\nAssumed: symbols go\n"
                              "Assumed: two\nAssumed: three\nAssumed: four\n")
        said = self.finish(self.step(next_line(out)))
        self.assertNotIn("kept", said)
        self.assertEqual(said.count("- Assumed:"), 3)
        self.assertEqual(said.count("Symbols go."), 1)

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

    def test_the_spaces_a_request_quotes_stay_in_every_text(self):
        for asked, want in (
                ('Make "  Hello World  " give "hello-world"', 'Make `"  Hello World  "` give "hello-world"'),
                ('Give "" for "   ".', 'Give "" for `"   "`'), ('Turn "a  b" into "a b"', 'Turn `"a  b"` into "a b"'),
                ('Keep `" x "` and "y"', 'Keep `" x "` and "y"'), ("Join the\n  words\tnow", "Join the words now")):
            with self.subTest(asked):
                points = [{**data.point(1), "text": asked}]
                self.assertIn(f"- P1 {want}: done, shown by", self.last(points=points))
                self.assertIn(f"- P1 {want}: **done, shown by**", lean_end.body(self.ctx))
        row = {"level": "NOTE", "file": "a.py", "line": 1, "says": 'gives "  x"', "input": '"   "'}
        self.assertEqual(lean_end_who.row_words([row]), ['a.py:1 with `"   "`: gives `"  x"`'])

    def test_the_readers_notes_are_whole_or_the_file_that_holds_them_is_named(self):
        long = "word " * 80 + "end"
        rows = [{"level": "NOTE", "file": "a.py", "line": 1, "says": "one " * 40 + "end", "input": ""},
                {"level": "NOTE", "file": "b.py", "line": 900, "says": "two (no such line in the file)", "input": ""},
                *({"level": "NOTE", "file": "c.py", "line": n, "says": f"note {n}", "input": ""} for n in range(3, 7))]
        self.record["reader"] = {"state": "read", "rows": rows, "looks": 1}
        said = self.last()
        self.assertIn("Its notes:\n  - a.py:1 " + "one " * 40 + "end\n  - b.py two\n  - c.py:3 note 3\n", said)
        self.assertIn("  - c.py:6 note 6", said)
        for words in ("no such line", " more\n", "..."):
            self.assertNotIn(words, said)
        self.assertNotIn("whole in", said)
        rows.append({"level": "NOTE", "file": "d.py", "line": 7, "says": long, "input": ""})
        said = self.last()
        self.assertRegex(said, r"  - d\.py:7 (word )+word\.\.\. \(whole in `\S+/reader-notes\.md`\)")
        rows[-1]["says"] = "The first sentence. " + long
        self.assertRegex(self.last(), r"  - d\.py:7 The first sentence\. \(whole in `\S+/reader-notes\.md`\)")
        rows[-1]["says"] = long
        self.last()
        with open(os.path.join(self.ctx.run, "reader-notes.md"), encoding="utf-8") as handle:
            self.assertIn(long, handle.read())
        self.assertIn(long, "\n".join(lean_end_who.reader_lines(self.record["reader"])))  # the pull request holds it

    def test_a_note_says_for_which_input_what_happens(self):
        rows = [{"level": "NOTE", "file": "a.py", "line": 3, "says": 'returns "a"', "input": "`' a '`"},
                {"level": "NOTE", "file": "b.py", "line": 4, "says": "odd (no concrete input)", "input": "n/a"}]
        self.assertEqual(lean_end_who.row_words(rows), ["a.py:3 with `' a '`: returns \"a\"", "b.py:4 odd"])

    def test_who_built_is_said_as_it_was_seen(self):
        for who, ran, want in (("self", False, "- Built in this session itself, by no helper."), ("self", True, "- Built in this"),
                               ("helper", True, "- Built by a helper on a stronger model"), ("helper", False, None)):
            with self.subTest(who=who, ran=ran):
                said = lean_end_who.builder_lines(data.DONE, {**data.MIDDLE, "who": who, "ran": ran})
                self.assertTrue(said[0].startswith(want) if want else said == [], said)

    def test_the_card_promises_no_builder_a_small_task_does_not_get(self):
        line = onboard_card.table()["helpers"]
        self.assertIn("myself", line)
        self.assertIn("second reader", line)


class Quoted(LeanWalk):
    """The request's own spaces, from points.md to the pull request."""

    def test_they_reach_the_last_message_and_the_pull_request(self):
        out = self.step(self.first())
        asked = 'slugify("  Hello World  ") returns "hello-world" and "   " returns "".'
        self.put(named(out, "points.md"), POINTS.format(request=asked, touches="none").replace(
            "slugify joins the words with a hyphen", asked))
        out = self.step(next_line(out))
        self.build(out)
        want = 'slugify(`"  Hello World  "`) returns "hello-world" and `"   "` returns ""'
        said = self.finish(self.step(next_line(out))).split("as it is:\n\n")[1].split("\nNEXT:")[0]
        self.assertIn(want, said)
        self.assertEqual(self.says(said), "")
        with open(os.path.join(self.spec(), ".run", "pr-body.md"), encoding="utf-8") as handle:
            self.assertIn(want, handle.read())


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
