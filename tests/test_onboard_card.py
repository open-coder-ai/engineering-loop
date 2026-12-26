"""The card before the first run in a project: every line true for the run at hand, printed whole, asked once."""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, rmtree, run_script, write
from lean_walk import named, next_line
from test_records_place import ORIGIN, Placed

sys.path.insert(0, SCRIPTS)
import lean_setup  # noqa: E402
import onboard  # noqa: E402
import onboard_card as cards  # noqa: E402
import onboard_card_seen as seen  # noqa: E402

TITLE = "Before I start: what happens and where things go"
PULL, LOCAL = "I open one pull request. You decide whether to merge it.", "there is no pull request"
INSIDE = "`.engineering-loop/` in this project, never in your commits"
OPEN_MARK = r"__[A-Z][A-Z_]*__"  # a mark nobody filled in; a folder's made-up name may hold a bare "__"


class Card(Placed):
    """The first light run in a project."""

    def first(self, *flags, name="slug-words", repo=None):
        """Return (exit code, output) of the line a run starts with."""
        code, out, err = run_script("lean_step.py", "next", name, *flags, env=self.env, cwd=repo or self.repo)
        return code, out + err

    def printed(self, out):
        """Return the card's own lines."""
        self.assertEqual((out.count(cards.OPEN), out.count(cards.CLOSE)), (1, 1), out)
        return out.split(cards.OPEN)[1].split(cards.CLOSE)[0].strip().splitlines()

    def full(self, *words):
        """Return the full path's card."""
        code, out = self.onboard("card", "--name", "slug-words", *words)
        self.assertEqual(code, 0, out)
        return self.printed(out)


class Marks(unittest.TestCase):
    """What the tests below look for in a card."""

    def test_a_mark_left_open_is_found_and_a_folders_name_is_none(self):
        for text in ("on `__MAIN__` stays", "in __PLACE__, never", "__A_NAME__"):
            self.assertRegex(text, OPEN_MARK)
        for text in ("/tmp/tmpeexy__nz/slug", "/tmp/tmp__a__/x", "/tmp/tmp__AB_c/x"):
            self.assertNotRegex(text, OPEN_MARK)


class Light(Card):
    """The light path's card."""

    def test_with_a_remote(self):
        self.git("remote", "add", "origin", ORIGIN)
        code, out = self.first()
        self.assertEqual(code, 1, out)
        lines = self.printed(out)
        text = "\n".join(lines)
        self.assertEqual(lines[0], f"**{TITLE}**")
        self.assertEqual(lines[-1], "Shall I set this up and start?")
        self.assertIn("You can change now", lines[-3])
        self.assertIn("a new branch, `loop/slug-words`. Your `main` branch stays as it is.", text)
        self.assertIn(PULL, text)
        self.assertNotIn(LOCAL, text)
        self.assertIn(f"| My notes: request, points, test results | {INSIDE} |", text)
        self.assertIn(f"`{self.home}`".replace("\\", "/"), text)
        self.assertRegex(text, r"\*\*Tests:\*\* `python3? -m unittest discover -s tests`, run once")
        self.assertNotIn("80", text.replace(self.home.replace("\\", "/"), ""))  # a made-up name may hold it
        self.assertNotRegex(text, OPEN_MARK)
        self.assertLessEqual(len(text.split()), 250)
        self.assertEqual(out.count("?"), text.count("?"), "one question, the card's")

    def test_nothing_is_made_before_the_yes(self):
        self.first()
        self.assertFalse(os.path.exists(self.own))
        self.assertEqual(self.git("branch", "--list", "loop/*"), "")
        self.assertFalse(os.path.exists(os.path.join(self.home, "repos.json")))

    def test_without_a_remote(self):
        text = "\n".join(self.printed(self.first()[1]))
        self.assertIn(LOCAL, text)
        self.assertNotIn("I open one pull request", text)

    def test_with_no_test_command(self):
        rmtree(os.path.join(self.repo, "tests"))
        out = self.first()[1]
        text = "\n".join(self.printed(out))
        self.assertIn("Which one runs them?", text)
        self.assertNotIn("your old tests", text)
        self.assertIn("--test-command '[command]'", next_line(out))

    def test_a_project_with_hooks_of_its_own_keeps_them_and_is_not_promised_others(self):
        write(self.repo, ".git/hooks/pre-push", "#!/bin/sh\nexit 0\n")
        out = self.first()[1]
        text = "\n".join(self.printed(out))
        self.assertIn("| Git hooks | none of mine: this project has its own |", text)
        self.assertNotIn("no git hooks", text)
        self.assertIn("--git-hooks no", next_line(out))
        os.remove(os.path.join(self.repo, ".git", "hooks", "pre-push"))
        self.git("config", "core.hooksPath", ".husky")
        self.assertIn("--git-hooks no", next_line(self.first()[1]))

    def test_a_runs_own_branch_is_never_the_default_one(self):
        self.git("checkout", "-q", "-b", "loop/slug-words")
        self.assertIn("Your `main` branch stays as it is.", self.first()[1])
        self.git("branch", "-m", "main", "master")
        self.assertIn("Your `master` branch stays as it is.", self.first()[1])

    def test_the_other_default_branch_is_named(self):
        self.git("branch", "-m", "trunk")
        self.assertIn("Your `trunk` branch stays", "\n".join(self.printed(self.first()[1])))

    def test_a_taken_name_says_why_the_notes_lie_beside_the_project(self):
        write(self.repo, ".engineering-loop/theirs.txt", "x\n")
        text = "\n".join(self.printed(self.first()[1]))
        self.assertIn(f"`{self.repo}-specs`, beside this project: it has a `.engineering-loop` that I can't recognise as mine".replace("\\", "/"), text)
        self.assertNotIn(INSIDE, text)

    def test_the_printed_line_sets_it_up_as_the_card_says_and_the_run_opens(self):
        out = self.first()[1]
        self.assertIn("onboard.py", next_line(out))
        self.assertEqual(self.onboard("run", "--short", "--no-models", "--git-hooks", "yes")[0], 0)
        code, out = self.first()
        self.assertEqual(code, 0, out)
        self.assertNotIn(TITLE, out)
        self.assertIn(self.own.replace("\\", "/"), named(out, "points.md"))

    def test_a_saved_folder_that_is_gone_is_said_once_and_the_one_inside_is_offered(self):
        old = os.path.join(self.side, "deleted", "tool-specs")
        self.assertEqual(self.link(old)[0], 0)
        rmtree(os.path.dirname(old))
        text = "\n".join(self.printed(self.first()[1]))
        self.assertIn(INSIDE + " (the folder saved for this project is gone)", text)
        self.assertNotIn(old.replace("\\", "/"), text)
        code, out = self.onboard("status")  # what the full path would make
        self.assertEqual(code, 1, out)
        self.assertIn(self.repo + "-specs", out)
        self.assertEqual(self.onboard("run", "--short", "--no-models", "--git-hooks", "yes")[0], 0)
        self.assertFalse(os.path.exists(old))
        self.assertEqual(lean_setup.gone(self.repo), "")
        self.assertEqual(self.first()[0], 0)

    def test_records_deleted_by_a_forced_clean_are_said_and_made_again(self):
        self.assertEqual(self.link(self.own)[0], 0)
        rmtree(self.own)
        self.assertIn(INSIDE + " (the folder saved", "\n".join(self.printed(self.first()[1])))

    def test_a_saved_folder_that_is_there_is_used(self):
        old = os.path.join(self.side, "tool-specs")
        self.assertEqual(self.link(old)[0], 0)
        self.assertIn(f"| `{old}` |".replace("\\", "/"), "\n".join(self.printed(self.first()[1])))


class Later(Card):
    """The three lines before every later run."""

    def test_the_build_step_says_branch_tests_and_notes_and_asks_nothing(self):
        self.assertEqual(self.onboard("run", "--short", "--no-models", "--git-hooks", "yes")[0], 0)
        self.env = {**self.env, "CLAUDE_CODE_SESSION_ID": "a-later-session", "CLAUDE_CODE_ENTRYPOINT": ""}
        code, out = self.first()
        path = named(out, "points.md")
        write(os.path.dirname(path), "points.md", "Request:\nMake a slug.\nP1: Make a slug.\nFiles: slug.py\n"
              "Touches: none\nAssumed: none\n")
        code, out = self.first()
        self.assertEqual(code, 0, out)
        self.assertIn("  - Branch: `loop/slug-words`; your `main` branch stays as it is.\n", out)
        self.assertRegex(out, r"  - Tests: new ones for the request, then `python3? -m unittest .*`, in a clean copy\.\n")
        self.assertIn(f"  - My notes: {INSIDE}.\n", out)
        self.assertNotIn(TITLE, out)
        self.assertEqual(self.onboard("card", "--again", "--name", "slug-words")[1].count("\n"), 3)


class Full(Card):
    """The full path's card."""

    def test_its_own_steps_limit_and_models(self):
        self.git("remote", "add", "origin", ORIGIN)
        text = "\n".join(self.full())
        for said in ("as a spec", "I write a plan", "written first and locked", "task by task", "A fresh helper",
                     PULL, "**Limit:** 80 helper runs and 5,000,000 tokens.", "which model explores, writes, reviews",
                     "-specs`, beside this project: the full path", "My notes: spec, plan, reviews"):
            self.assertIn(said, text)
        self.assertTrue(text.endswith("Shall I set this up and start?"))
        self.assertLessEqual(len(text.split()), 250)
        self.assertNotRegex(text, OPEN_MARK)

    def test_without_a_remote(self):
        self.assertIn(LOCAL, "\n".join(self.full()))

    def test_a_folder_that_is_no_repository_yet(self):
        plain = os.path.join(self.side, "plain")
        os.mkdir(plain)
        code, out = self.onboard("card", "--name", "slug-words", cwd=plain)
        self.assertEqual(code, 0, out)
        self.assertIn("plain-specs`, beside this project", out)
        self.assertEqual(os.listdir(plain), [])

    def test_a_larger_project_is_told_its_records_lie_outside(self):
        code, out = self.onboard("card", "--project")
        self.assertEqual(code, 0, out)
        self.assertIn(f"{self.repo}-specs".replace("\\", "/"), out)
        self.assertIn("outside the project", out)


class Shown(Placed):
    """The stop hook tells once when a printed card reached nobody."""

    def stop(self, *entries, message="done", session="s-card"):
        """Return the Stop hook's reason for a session with this transcript, or ''."""
        transcript = os.path.join(self.side, "session.jsonl")
        with open(transcript, "w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(entry) + "\n" for entry in entries)
        event = {"hook_event_name": "Stop", "session_id": session, "cwd": self.repo, "transcript_path": transcript,
                 "last_assistant_message": message}
        code, out, err = run_script("project_rules_hook.py", env=self.env, cwd=self.repo, stdin=json.dumps(event))
        self.assertEqual(code, 0, err)
        return json.loads(out).get("reason", "") if out.strip() else ""

    def result(self):
        """Return the transcript's entry of the tool that printed the card: no words of the lead."""
        return {"type": "user", "message": {"content": [{"type": "tool_result", "content": TITLE}]}}

    def test_a_dropped_card_is_told_once(self):
        seen.mark("s-card")
        self.assertIn("setup card was printed", self.stop(self.result()))
        self.assertEqual(self.stop(self.result()), "")

    def test_a_card_in_the_last_words_an_earlier_answer_or_a_question_is_shown(self):
        answer = {"type": "assistant", "message": {"content": [{"type": "text", "text": f"**{TITLE}**"}]}}
        asked = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "AskUserQuestion", "input": {"questions": [{"question": TITLE}]}}]}}
        for entries, message in (((), f"**{TITLE}**\n..."), ((self.result(), answer), "ok"), ((asked,), "ok")):
            seen.mark("s-card")
            self.assertEqual(self.stop(*entries, message=message), "")

    def test_what_cannot_be_read_and_another_session_hold_nothing(self):
        seen.mark("s-card")
        self.assertEqual(self.stop(self.result(), session="s-other"), "")
        event = {"session_id": "s-card", "transcript_path": os.path.join(self.side, "none.jsonl")}
        self.assertEqual(seen.dropped(event), "")

    def test_the_run_leaves_the_mark_where_the_client_names_its_session(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-card"}):
            with mock.patch("sys.stdout"):
                self.assertEqual(onboard.main(["card", "--name", "slug-words", "--repo", self.repo]), 0)
        self.assertIn("setup card was printed", self.stop(self.result()))


if __name__ == "__main__":
    unittest.main()
