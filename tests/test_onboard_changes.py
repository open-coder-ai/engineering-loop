"""The changes the card offers work, in plain words, and nothing is made or saved before the yes."""
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, SH, write
from lean_walk import next_line
from test_onboard_card import Card
from test_records_place import ORIGIN

sys.path.insert(0, SCRIPTS)
import check_settings  # noqa: E402
import loop_paths  # noqa: E402
import onboard_card as cards  # noqa: E402
import onboard_changes as changes  # noqa: E402

ASK = "Shall I set this up and start?"
OTHER = "python3 -m unittest tests.test_a"


def held(*folders):
    """Return every file and folder below these, with its bytes; git's own index is refreshed by any read."""
    found = {}
    for top in folders:
        for folder, names, files in os.walk(top):
            found.update({os.path.join(folder, name): None for name in names})
            for name in files:
                path = os.path.join(folder, name)
                with open(path, "rb") as handle:
                    found[path] = handle.read() if name != "index" else None
    return found


class Changing(Card):
    """A first run whose person wants something else than the card says."""

    def setUp(self):
        super().setUp()
        self.notes = os.path.join(self.side, "my notes")

    def change(self, *flags, code=1):
        """Return the output of the card's line with these changes."""
        got, out = self.first(*flags)
        self.assertEqual(got, code, out)
        return out

    def yes(self, out):
        """Run the printed NEXT line as the person's yes does; return its output."""
        done = subprocess.run([SH, "-c", next_line(out)], cwd=self.repo, capture_output=True, text=True, check=False,
                              encoding="utf-8", errors="replace", env={**os.environ, **self.env}, timeout=600)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def unit(self):
        """Return the test line of the settings file."""
        text = check_settings.read(loop_paths.locate(self.repo)["settings"])
        return check_settings.line_of(text, "Unit tests")

    def hooked(self):
        """Say whether the loop's git hooks are in this copy of the project."""
        return os.path.exists(os.path.join(self.repo, ".git", "hooks", "pre-push"))

    def body(self, out):
        """Return the changed lines without the question, the question asserted."""
        lines = self.printed(out)
        self.assertEqual(lines[-1], ASK)
        return [line for line in lines[:-1] if line]


class Works(Changing):
    """Each change, and two at once, through the program."""

    def test_another_folder_for_the_notes(self):
        out = self.change("--notes", self.notes)
        (row,) = self.body(out)
        self.assertEqual(row, "| My notes: request, points, test results | "
                              f"`{self.notes}`, the folder you named |".replace("\\", "/"))
        self.assertFalse(os.path.exists(self.notes))
        self.yes(out)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.notes)
        self.assertFalse(os.path.exists(self.own))

    def test_another_test_command(self):
        out = self.change("--test-command", OTHER)
        (line,) = self.body(out)
        self.assertEqual(line, f"**Tests:** `{OTHER}`, saved as you gave it; the run is the first to run it.")
        self.yes(out)
        self.assertEqual(self.unit(), f"`{OTHER}`")

    def test_no_tests_yet(self):
        lines = self.body(self.change("--test-command", "none"))
        self.assertIn("**Tests:** none yet, as you say.", lines)
        self.assertTrue(any("no tests I found" in line for line in lines), lines)

    def test_no_git_hooks(self):
        out = self.change("--git-hooks", "no")
        self.assertEqual(self.body(out), ["| Git hooks | none are added |"])
        self.yes(out)
        self.assertFalse(self.hooked())
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.own)

    def test_two_at_once_and_a_third_added_later(self):
        out = self.change("--notes", self.notes, "--git-hooks", "no")
        self.assertEqual(len(self.body(out)), 2)
        line = re.search(r"(?m)run this line with it added: (.+)$", out).group(1)
        words = shlex.split(line)
        out = self.change(*words[words.index("slug-words") + 1:], "--test-command", OTHER)
        self.assertEqual(len(self.body(out)), 3)
        self.yes(out)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.notes)
        self.assertEqual(self.unit(), f"`{OTHER}`")
        self.assertFalse(self.hooked())

    def test_what_the_card_says_already_is_no_change(self):
        out = self.change("--notes", ".engineering-loop", "--git-hooks", "yes")
        self.assertEqual(self.body(out), ["That is what the card says already."])

    def test_a_folder_that_holds_this_projects_settings_is_taken_as_it_is(self):
        self.assertEqual(self.onboard("run", "--short", "--no-models", "--specs", self.notes)[0], 0)
        os.remove(os.path.join(self.home, "repos.json"))
        out = self.change("--notes", self.notes)
        self.assertIn("**Tests:** as the settings in that folder say.", self.body(out))
        self.assertIn("| Git hooks | none are added |", self.body(out))
        self.yes(out)
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.notes)

    def test_another_folder_wins_over_a_saved_one_without_settings(self):
        self.assertEqual(self.link(os.path.join(self.side, "old"))[0], 0)
        self.yes(self.change("--notes", self.notes))
        self.assertEqual(loop_paths.locate(self.repo)["specs"], self.notes)

    def test_the_runs_own_flags_stay(self):
        self.assertIn("--care", next_line(self.change("--care", "--git-hooks", "no")))


class Untouched(Changing):
    """No yes, no trace."""

    def test_the_card_a_change_a_refused_change_and_a_no_leave_everything_as_it_was(self):
        self.git("remote", "add", "origin", ORIGIN)
        before = held(self.repo, self.home, self.side)
        self.env["CLAUDE_CODE_SESSION_ID"] = "s-untouched"
        self.first()
        self.change("--notes", self.notes, "--test-command", OTHER, "--git-hooks", "no")
        self.change("--notes", os.path.join(self.repo, "specs"))
        for words in ((), ("--specs", self.notes), ("--git-hooks", "no")):
            self.full(*words)
        self.assertEqual(held(self.repo, self.home, self.side), before)

    def test_a_home_that_is_not_there_is_not_made(self):
        shutil.rmtree(self.home)
        self.first()
        self.change("--git-hooks", "no")
        self.assertFalse(os.path.exists(self.home))
        os.mkdir(self.home)


class Cannot(Changing):
    """An answer that cannot be carried out is said, and asked again."""

    def cannot(self, words, *flags):
        """Assert these flags are refused with these words and the default is not offered instead."""
        out = self.change(*flags)
        self.assertIn(words, out)
        self.assertIn("ask", out)
        self.assertNotIn(cards.OPEN, out)
        self.assertNotIn("onboard.py", next_line(out))
        again = shlex.split(next_line(out))
        code, said = self.first(*again[again.index("slug-words") + 1:])
        self.assertEqual(code, 1)
        self.assertNotIn(cards.OPEN, said, "the printed line went on without an answer")
        return out

    def test_a_folder_inside_the_project_or_another_repository(self):
        self.cannot("inside the project folder", "--notes", os.path.join(self.repo, "specs"))
        other = os.path.join(self.side, "other")
        os.mkdir(other)
        self.git("init", "-q", repo=other)
        self.cannot("inside another git repository", "--notes", os.path.join(other, "notes"))
        self.cannot("records folder of another clone", "--notes", os.path.join(other, ".engineering-loop"))

    def test_a_folder_in_use_or_that_cannot_be_written(self):
        write(self.side, "full/x.txt", "x\n")
        self.cannot("is not empty and is not a git repository", "--notes", os.path.join(self.side, "full"))
        self.cannot("is not a folder", "--notes", os.path.join(self.side, "full", "x.txt", "notes"))
        with mock.patch.object(changes, "writable", return_value=False):
            said = changes.problems(self.repo, {"notes": self.notes}, True)
        self.assertIn("cannot be written", said["notes"])

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "this account can write everywhere, or the system does not say")
    def test_a_folder_the_account_cannot_write(self):
        locked = os.path.join(self.side, "locked")
        os.mkdir(locked, 0o555)
        self.cannot("cannot be written", "--notes", os.path.join(locked, "notes"))

    def test_the_loops_own_home(self):
        self.cannot("the loop's own folder", "--notes", self.home)

    def test_a_command_that_is_not_there_or_is_no_command(self):
        self.cannot("`no-such-program-x` was not found", "--test-command", "no-such-program-x --all")
        self.cannot("marks where", "--test-command", "[command]")
        self.cannot("one line", "--test-command", "a\nb")

    def test_a_good_answer_beside_a_bad_one_is_kept_for_the_next_try(self):
        out = self.cannot("not found", "--test-command", "no-such-program-x", "--git-hooks", "no")
        self.assertIn("--git-hooks no", next_line(out))

    def test_hooks_where_the_project_has_its_own(self):
        write(self.repo, ".git/hooks/pre-push", "#!/bin/sh\nexit 0\n")
        self.cannot("git hooks of its own", "--git-hooks", "yes")

    def test_everyday_commands_are_taken(self):
        write(self.repo, "run-tests.sh", "exit 0\n")
        for line in ("cd web && npm test", "CI=1 python3 -m unittest", "./run-tests.sh", "sh run-tests.sh -v", "none"):
            self.assertEqual(changes.problems(self.repo, {"test_command": line}, True), {}, line)


class Later(Changing):
    """A project that is set up."""

    def test_the_flags_of_the_card_change_nothing_there_and_the_way_is_named(self):
        self.assertEqual(self.onboard("run", "--short", "--no-models", "--git-hooks", "yes")[0], 0)
        out = self.change("--git-hooks", "no")
        self.assertIn("is set up already", out)
        self.assertIn(loop_paths.locate(self.repo)["settings"].replace("\\", "/"), out)
        self.assertEqual(self.first("--notes", self.own)[0], 0)

    def test_the_last_of_the_three_lines_says_how_to_change_the_settings(self):
        self.assertEqual(self.onboard("run", "--short", "--no-models", "--git-hooks", "yes")[0], 0)
        out = self.onboard("card", "--again", "--name", "slug-words")[1]
        settings = loop_paths.locate(self.repo)["settings"].replace("\\", "/")
        self.assertEqual(len(out.strip().splitlines()), 3)
        self.assertTrue(out.strip().endswith(f"To change this: edit `{settings}`; another folder for the notes: "
                                             "`--specs <folder>`."), out)


class Full(Changing):
    """The same on the full path."""

    def test_the_changed_lines_and_the_words_for_the_setup_line(self):
        code, out = self.onboard("card", "--name", "slug-words", "--specs", self.notes, "--test-command", OTHER,
                                 "--git-hooks", "no")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.body(out)), 3)
        self.assertIn("--git-hooks no", out.split(cards.CLOSE)[1])
        code, out = self.onboard("card", "--name", "slug-words", "--specs", os.path.join(self.repo, "x"))
        self.assertEqual(code, 1, out)
        self.assertNotIn(cards.OPEN, out)

    def test_the_setup_line_takes_the_command(self):
        models = [word for group in ("explore", "write", "review", "lead") for word in (f"--model-{group}", "m-x")]
        code, out = self.onboard("run", "--first-run", *models, "--test-command", OTHER, "--specs", self.notes)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.unit(), f"`{OTHER}`")


if __name__ == "__main__":
    unittest.main()
