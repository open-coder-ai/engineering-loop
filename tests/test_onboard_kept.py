"""Setup keeps the notes on this computer unless asked, keeps what was there, and names what it runs."""
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_onboard_all_or_nothing import Base
from test_records_place import Placed
import test_onboard

sys.path.insert(0, SCRIPTS)
import lean_setup  # noqa: E402
import loop_paths  # noqa: E402
import onboard  # noqa: E402
import onboard_detect  # noqa: E402
import onboard_make  # noqa: E402
import onboard_remote  # noqa: E402

ADDRESS = "https://example.invalid/octo/notes.git"
REMOTE = ("push", "ls-remote", "fetch", "clone")
STAYS = "the notes stay on this computer"


class Recorded(Base):
    """Setup with every remote operation replaced by a recorder."""

    def run_setup(self, *words, fail=None):
        """Run setup in this process; return (exit code, what it said, the folders pushed)."""
        real, pushed = loop_paths.run_git, []

        def run_git(folder, *args):
            """Record a remote operation instead of doing it."""
            if args[:1] and args[0] in REMOTE:
                if args[0] == "push":
                    pushed.append(os.path.realpath(folder))
                return 0, "", ""
            return real(folder, *args)
        broken = mock.patch.object(onboard_make, fail or "next_line",
                                   **({"side_effect": onboard_make.StepFailed("boom")} if fail else {"wraps": str}))
        with mock.patch.dict(os.environ, self.env), mock.patch.object(loop_paths, "run_git", run_git), broken, \
                mock.patch.object(onboard_remote, "gh", return_value=(0, "octo", "")), \
                mock.patch.object(onboard_remote, "readable", return_value=True), \
                mock.patch.object(onboard_remote, "form", lambda folder, url: (url, "https")), \
                mock.patch("sys.stdout", io.StringIO()) as out, mock.patch("sys.stderr", io.StringIO()) as err:
            code = onboard.main(["run", "--repo", self.project, *words, *test_onboard.MODELS])
        return code, out.getvalue() + err.getvalue(), pushed

    def clone(self, name="mine-notes", origin=True):
        """Make a notes repository of the person's own, with a remote."""
        folder = os.path.join(self.top, name)
        os.mkdir(folder)
        self.git(folder, "init", "-q")
        if origin:
            self.git(folder, "remote", "add", "origin", ADDRESS)
        return folder

    def tree(self, folder):
        """Return every file of a folder with its bytes, and every folder."""
        found = {}
        for where, below, names in os.walk(folder):
            found.update({os.path.join(where, name): None for name in below})
            for name in names:
                with open(os.path.join(where, name), "rb") as handle:
                    found[os.path.join(where, name)] = handle.read()
        return found


class NotesStay(Recorded):
    """A push of the notes repository needs `--remote github` in this run."""

    def test_a_named_folder_with_a_remote_is_not_pushed(self):
        self.git(self.project, "init", "-q")
        for words in ((), ("--remote", "local")):
            with self.subTest(words=words):
                specs = self.clone(f"notes{len(words)}")
                loop_home = self.env["ENGINEERING_LOOP_HOME"] = os.path.join(self.top, f"loop-home{len(words)}")
                code, said, pushed = self.run_setup("--specs", specs, *words)
                self.assertEqual((code, pushed), (0, []), said + loop_home)
                self.assertIn(STAYS, said)

    def test_a_linked_folder_and_a_saved_default_are_not_pushed(self):
        self.git(self.project, "init", "-q")
        for flags in ((), ("--default",)):
            with self.subTest(flags=flags):
                specs = self.clone(f"notes{len(flags)}")
                self.env["ENGINEERING_LOOP_HOME"] = os.path.join(self.top, f"loop-home{len(flags)}")
                other = self.project
                if flags:
                    other = self.clone("other-project", origin=False)
                subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_paths.py"), "set", "--repo", other,
                                "--specs", specs, *flags], env={**os.environ, **self.env}, check=True,
                               capture_output=True)
                code, said, pushed = self.run_setup()
                self.assertEqual((code, pushed), (0, []), said)

    def test_a_run_again_pushes_only_when_asked_anew(self):
        specs = os.path.join(self.top, "proj-specs")
        code, said, pushed = self.run_setup("--git-init", "--remote", "local")
        self.assertEqual((code, pushed), (0, []), said)
        self.git(specs, "remote", "add", "origin", ADDRESS)  # ahead of an upstream it never had
        for words in ((), ("--remote", "local")):
            with self.subTest(words=words):
                code, said, pushed = self.run_setup(*words)
                self.assertEqual((code, pushed), (1, []), said)
                self.assertIn(STAYS, said)
        code, said, pushed = self.run_setup("--remote", "github")
        self.assertEqual((code, pushed), (0, [os.path.realpath(specs)]), said)

    def test_a_run_again_with_an_unborn_branch_pushes_nothing(self):
        specs = self.clone()
        self.git(self.project, "init", "-q")
        write(specs, "proj/engineering-loop.md", "mine\n")
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(onboard_make.quiet(loop_paths.main, "set", "--repo", self.project, "--specs", specs)[0],
                             0)
        code, said, pushed = self.run_setup("--remote", "local")
        self.assertEqual((code, pushed), (1, []), said)

    def test_the_github_choice_pushes_to_the_remote_a_named_folder_has(self):
        self.git(self.project, "init", "-q")
        specs = self.clone()
        code, said, pushed = self.run_setup("--specs", specs, "--remote", "github")
        self.assertEqual((code, pushed), (0, [os.path.realpath(specs)]), said)


class WhatWasThereStays(Recorded):
    """A settings file at the place is kept; a failed setup takes back what it made."""

    def test_a_settings_file_at_the_place_is_not_replaced_and_nothing_is_made(self):
        for words in ((), ("--specs",)):
            with self.subTest(words=words):
                specs = self.clone(f"notes{len(words)}" if words else "proj-specs", origin=False)
                write(specs, "proj/engineering-loop.md", "my own settings\n")
                before = self.tree(specs)
                code, said, _ = self.run_setup("--git-init", *words, *([specs] if words else []))
                self.assertEqual(code, 1, said)
                self.assertIn("set --specs", said)
                self.assertEqual(self.tree(specs), before)
                self.assertEqual(os.listdir(self.project), [])
                self.assertFalse(os.path.exists(os.path.join(self.top, "loop-home", "repos.json")))

    def test_a_failed_setup_leaves_an_empty_named_folder_empty(self):
        specs = os.path.join(self.top, "empty-notes")
        os.mkdir(specs)
        code, said, _ = self.run_setup("--git-init", "--specs", specs, fail="commit")
        self.assertEqual(code, 1, said)
        self.assertEqual(os.listdir(specs), [])

    def test_a_failed_setup_takes_back_its_claim_of_a_folder_that_was_there(self):
        specs = self.clone(origin=False)
        write(specs, "proj/kept.md", "kept\n")
        before = sorted(os.listdir(os.path.join(specs, "proj")))
        code, said, _ = self.run_setup("--git-init", "--specs", specs, fail="commit")
        self.assertEqual(code, 1, said)
        self.assertEqual(sorted(os.listdir(os.path.join(specs, "proj"))), before)


class CardNamesWhatRuns(Placed):
    """Every command setup runs in the project is on the card, with the folder."""

    def setUp(self):
        super().setUp()
        write(self.repo, "Makefile", "test:\n\techo t\nlint:\n\techo l\n")
        self.commit("make")

    def short_card(self, **wishes):
        """Return the card a small run shows before its setup."""
        return "\n".join(lean_setup.setup_offer(self.repo, "slug-words", wishes)[0])

    def full_card(self):
        """Return the card of the full setup."""
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(onboard.main(["card", "--repo", self.repo]), 0, out.getvalue())
        return out.getvalue()

    def run_after(self, *words):
        """Run setup; return (the commands it ran, the folders they ran in)."""
        ran = []

        def ended(command, root, seconds, env):
            """Record a command instead of running it."""
            ran.append((command, root))
            return subprocess.CompletedProcess(command, 0, "", "")
        with mock.patch.object(onboard_detect, "ended", ended), mock.patch("sys.stdout", io.StringIO()) as out, \
                mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(onboard.main(["run", "--repo", self.repo, *words]), 0, out.getvalue() + err.getvalue())
        return [command for command, _ in ran], {root for _, root in ran}

    def check(self, card, words):
        """Hold the card to what setup then runs; return the commands run."""
        commands, folders = self.run_after(*words)
        self.assertIn("make lint", commands)
        line = next(line for line in card.splitlines() if line.startswith("**Setup runs"))
        for command in commands:
            self.assertIn(f"`{command}`", line)
        for folder in folders:
            self.assertIn(f"`{folder}`".replace("\\", "/"), line)
        return commands

    def test_the_short_setup(self):
        self.check(self.short_card(), ("--short", "--no-models"))

    def test_a_command_the_person_typed_is_not_named_as_run(self):
        card = self.short_card(test_command="echo typed")
        commands = self.check(card, ("--short", "--no-models", "--test-command", "echo typed"))
        self.assertNotIn("echo typed", commands)
        self.assertNotIn("`echo typed`", next(line for line in card.splitlines() if line.startswith("**Setup runs")))

    def test_the_full_setup(self):
        self.check(self.full_card(), (*test_onboard.MODELS, "--first-run", "--try-commands"))

if __name__ == "__main__":
    unittest.main()
