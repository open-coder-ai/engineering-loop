"""Notes inside the project at their edges: a folder deleted, moved, copied or taken over while a run is open, and
settings changed behind it. Each is said truly, and nothing is believed that the loop's home does not know."""
import os
import re
import shutil
import sys
import unittest
from unittest import mock

import records_known
from helpers import SCRIPTS, run_script, write
from lean_walk import next_line
from test_lean_lost import Swept
from test_records_owner import SETUP, Owner

sys.path.insert(0, SCRIPTS)
import agent_seal  # noqa: E402
import lean_reader  # noqa: E402

FOLDER = records_known.FOLDER
WHY = "the full path keeps its own in a folder beside the project"


class FullPath(Owner):
    """The full path never writes its records into the project, whatever stands there now."""

    def test_no_reservation_or_write_after_the_folder_was_deleted(self):
        self.set_up()
        shutil.rmtree(self.own)
        for words in (("split", "add", "--single"), ("add", "--name", "slug-words"), ("recover",),
                      ("move", "slug-words", "--to", "single"), ("drop", "slug-words")):
            code, out, err = run_script("loop_features.py", *words, env=self.env, cwd=self.repo)
            self.assertNotEqual(code, 0, words)
            self.assertIn(WHY, out + err, words)
        code, out, err = run_script("loop_paths.py", "reserve", "--slug", "slug-words", env=self.env, cwd=self.repo)
        self.assertNotEqual(code, 0, out + err)
        self.assertIn(WHY, out + err)
        self.assertFalse(os.path.lexists(self.own))
        self.assertEqual(self.onboard("status")[0], 2)

    def test_a_folder_named_for_one_call_is_asked_the_same(self):
        self.set_up()
        code, out, err = run_script("loop_features.py", "add", "--name", "slug-words", "--specs", self.own, env=self.env,
                                    cwd=self.repo)
        self.assertNotEqual(code, 0, out)
        self.assertIn(WHY, out + err)


class Settings(Swept):
    """A changed line of the settings file is shown, old and new, and waits for a yes."""

    def change(self, old, new):
        """Write another line into the settings file."""
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(old, text)
        write(self.project, "engineering-loop.md", text.replace(old, new))

    def test_any_changed_line_stops_with_old_and_new(self):
        for old, new in (("review [unset]", "review [tiny-x]"), ("- Merge policy: pr-only", "- Independent check: never"),
                         ("- Default branch: main", "- Default branch: gone")):
            with self.subTest(new=new):
                case = Settings("until")
                try:
                    case.setUp()
                    out = case.until("built")
                    case.change(old, new)
                    code, out = case.loose(next_line(out))
                    self.assertEqual(code, 1, out)
                    self.assertIn("changed since", out)
                    self.assertIn(old, out.split("Now:")[0])
                    self.assertIn(new, out.split("Now:")[1])
                    self.assertIn("accept-commands --hash ", next_line(out))
                    self.assertNotIn("fatal:", out)
                    self.assertEqual("slug as it is", case.git("log", "-1", "--format=%s", "loop/slug").strip())
                finally:
                    case.doCleanups()

    def test_a_change_between_two_runs_is_shown_too_and_line_ends_are_none(self):
        self.until("points")
        self.change("- Merge policy: pr-only\n", "- Merge policy: pr-only  \n\n")
        self.assertNotIn("changed since", self.loose(self.first())[1])
        self.change("- Commit subjects: conventional", "- Commit subjects: own")
        code, out = self.loose(self.first(name="other-task"))
        self.assertEqual(code, 1, out)
        self.assertIn("- Commit subjects: own", out)


class LostGit(Swept):
    """An honest cleaning of nested git folders takes the notes' own."""

    CLEAN = "find . -mindepth 2 -name .git -exec rm -rf {} +"

    def test_the_run_says_it_makes_it_again_and_goes_on(self):
        out = self.until("built")
        ident = os.path.join(self.specs, ".git", "engineering-loop-id")
        with open(ident, encoding="ascii") as handle:
            was = handle.read()
        self.loose(self.CLEAN)
        self.assertFalse(os.path.exists(ident))
        said = self.onward(out)
        self.assertIn("had lost their git folder", said[0])
        self.assertNotIn("did not write", said[0])
        self.assertIn("The run is over.", said[-1])
        with open(ident, encoding="ascii") as handle:
            self.assertEqual(was, handle.read())
        self.assertEqual("", self.git("status", "--porcelain", repo=self.specs).strip())

    def test_with_no_run_open_it_is_made_again_too(self):
        self.onward(self.until("built"))
        self.loose(self.CLEAN)
        code, out = self.loose(self.first(name="other-task"))
        self.assertEqual(code, 0, out)
        self.assertIn("had lost their git folder", out)

    def test_a_file_changed_or_put_there_since_is_not_vouched_for(self):
        self.until("built")
        self.loose(self.CLEAN)
        write(self.specs, "README.md", "another\n")
        code, out = self.loose(self.first())
        self.assertEqual(code, 1, out)
        self.assertIn("(README.md)", out)
        self.assertFalse(os.path.lexists(os.path.join(self.specs, ".git")))


class Doubt(Owner):
    """Moved or copied: said only where it can be told."""

    def copied(self, away=True):
        """Copy the project; with `away` the first one is not there any more. Return the copy."""
        self.set_up()
        self.assertEqual(self.first()[0], 0)
        copy = os.path.join(self.side, "copy")
        shutil.copytree(self.repo, copy, symlinks=True)
        if away:
            self.gone = os.path.join(self.side, "unmounted")
            os.rename(self.repo, self.gone)
            self.addCleanup(lambda: os.path.exists(self.gone) and os.rename(self.gone, self.repo))
        return copy

    def test_a_copy_whose_first_is_away_asks_and_takes_nothing(self):
        copy = self.copied()
        code, out = self.first(repo=copy)
        self.assertEqual(code, 1, out)
        self.assertIn("can't tell whether this project was moved or copied", out)
        self.assertNotIn("lay elsewhere", out)
        os.rename(self.gone, self.repo)
        code, out = self.first()
        self.assertEqual(code, 0, out)
        self.assertNotIn("copy", out)

    def test_the_answer_moved_takes_the_notes_and_the_open_run(self):
        copy = self.copied()
        line = next_line(self.first(repo=copy)[1])
        code, out, err = run_script("loop_paths.py", "set", "--specs", os.path.join(copy, FOLDER), env=self.env, cwd=copy)
        self.assertEqual(code, 0, out + err)
        self.assertIn("loop_paths.py", line)
        code, out = self.first(repo=copy)
        self.assertEqual(code, 0, out)
        self.assertIn("lay elsewhere", out)
        os.rename(self.gone, self.repo)
        out = self.first()[1]
        self.assertIn("the same notes as", out)
        self.assertNotIn("is a copy", out)

    def test_the_answer_copied_gives_it_notes_of_its_own(self):
        copy = self.copied()
        out = self.first(repo=copy)[1]
        beside = re.search(r"--notes '?([^'\s]+)'?", out).group(1)
        code, out = self.first("--notes", beside, repo=copy)
        self.assertIn("Before I start", out)
        self.assertEqual(self.onboard(*SETUP, cwd=copy)[0], 0)
        self.assertEqual(self.first(repo=copy)[0], 0)
        self.assertEqual(self.specs(copy), os.path.realpath(beside))
        shutil.rmtree(beside)

    def test_with_both_there_neither_is_called_the_copy(self):
        copy = self.copied(away=False)
        out = self.first(repo=copy)[1]
        self.assertIn("the same notes as", out)
        self.assertNotIn("is a copy", out)


class OpenRun(Swept):
    """Another folder for the notes while a small run is open."""

    def test_it_stops_and_names_the_run(self):
        out = self.until("built")
        other = os.path.join(self.env["ENGINEERING_LOOP_HOME"] + "-away")
        code, said, err = run_script("loop_paths.py", "set", "--init", "--specs", other, env=self.env, cwd=self.repo)
        self.assertEqual(code, 2, said + err)
        self.assertIn("slug", said + err)
        self.assertIn("drop slug", said + err)
        self.assertFalse(os.path.lexists(other))
        self.assertIn("The run is over.", self.onward(out)[-1])
        code, said, err = run_script("loop_paths.py", "set", "--init", "--specs", other, env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, said + err)
        shutil.rmtree(other)

    def test_the_same_folder_again_is_no_change(self):
        self.until("built")
        code, said, err = run_script("loop_paths.py", "set", "--specs", self.specs, env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, said + err)


class Said(Swept):
    """Words that are true."""

    def test_the_later_lines_do_not_promise_what_git_does_not_do(self):
        def lines():
            return run_script("onboard.py", "card", "--again", "--name", "slug", env=self.env, cwd=self.repo)[1]
        self.assertIn("never in your commits", lines())
        write(self.repo, ".gitignore", "!*/\n")
        self.assertNotIn("never in your commits", lines())
        self.assertIn("git does not leave it out", lines())

    def test_a_reply_that_does_not_count_is_not_called_unseen(self):
        out = self.until("checked")
        self.assertIn("reader-agent, model", out)
        model = re.search(r"reader-agent, model (\S+),", out).group(1)
        prompt = out[out.index("RUN-LOG: "):].split("\nNEXT: ")[0] + "\nBe kind."
        call = {"tool_name": "Agent", "tool_use_id": "u9", "tool_input": {
            "subagent_type": "engineering-loop:reader-agent", "model": model, "prompt": prompt}}
        self.hook("run_log_hook.py", call, "pre")
        self.hook("run_log_hook.py", {**call, "tool_response": {"content": [
            {"type": "text", "text": "NOTHING FOUND\nEND\n"}], "totalDurationMs": 5}}, "post")
        said = self.loose(next_line(out))[1]
        self.assertNotIn("No reply", said)
        self.assertIn("does not count", said)
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual({}, agent_seal.held(self.spec()).get("returned", {}))
            self.assertTrue(lean_reader.AGENT)


if __name__ == "__main__":
    unittest.main()
