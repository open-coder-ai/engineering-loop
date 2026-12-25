"""The full path keeps its notes beside the project: in a new one, in one a small run set up, and before a small run."""
import os
import re
import shlex
import subprocess
import unittest

from helpers import SH, run_script
from lean_walk import named
from test_onboard_card import Card

SHORT = ("run", "--short", "--no-models", "--git-hooks", "no")
FULL = ("run", "--first-run", "--try-commands", *(word for group in ("explore", "write", "review", "lead")
                                for word in (f"--model-{group}", "m-x")))
WHY = "set up by a small run, and the full path keeps its own in a folder beside the project: nothing was started."


class Beside(Card):
    """Which folder each path takes, and what a change of path makes."""

    def setUp(self):
        super().setUp()
        self.beside = self.repo + "-specs"
        self.addCleanup(self.gone)

    def gone(self):
        """Remove the folder beside the project, which is made outside the test's own folders."""
        subprocess.run([SH, "-c", f"rm -r {shlex.quote(self.beside)}"], capture_output=True, check=False)

    def features(self, *words):
        """Run loop_features.py; return (exit code, output)."""
        code, out, err = run_script("loop_features.py", *words, env=self.env, cwd=self.repo)
        return code, out + err

    def everything(self, folder):
        """Return every file below a folder with its bytes."""
        found = {}
        for top, _, files in os.walk(folder):
            for name in files:
                with open(os.path.join(top, name), "rb") as handle:
                    found[os.path.join(top, name)] = handle.read()
        return found

    def test_a_new_setup_for_the_full_path_lies_beside_the_project(self):
        text = "\n".join(self.full())
        self.assertIn(f"`{self.beside}`, beside this project: the full path keeps its notes there".replace("\\", "/"), text)
        self.assertNotIn(".engineering-loop/` in this project", text)
        code, out = self.onboard(*FULL)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isdir(os.path.join(self.beside, ".git")))
        self.assertFalse(os.path.lexists(self.own))
        for words in (("split", "add", "--single"), ("add", "--name", "slug-words", "--split", "single")):
            self.assertEqual(self.features(*words)[0], 0)

    def test_a_small_run_uses_the_folder_beside_that_the_full_path_took(self):
        self.assertEqual(self.onboard(*FULL)[0], 0)
        code, out = self.first()
        self.assertEqual(code, 0, out)
        self.assertTrue(named(out, "points.md").startswith(self.beside.replace("\\", "/")), out)
        self.assertFalse(os.path.lexists(self.own))

    def test_the_full_path_stops_where_a_small_run_put_its_notes_and_its_command_goes_on(self):
        self.assertEqual(self.onboard(*SHORT)[0], 0)
        before, home = self.everything(self.repo), self.everything(self.home)
        for code, words in ((2, ("status",)), (1, ("card", "--name", "slug-words")), (1, FULL)):
            found, out = self.onboard(*words)
            self.assertEqual(found, code, out)
            self.assertIn(WHY, out)
        for words in (("split", "add", "--single"), ("add", "--name", "slug-words")):
            found, out = self.features(*words)
            self.assertNotEqual(found, 0, out)
            self.assertIn(WHY, out)
        self.assertEqual((before, home), (self.everything(self.repo), self.everything(self.home)))
        self.assertFalse(os.path.lexists(self.beside))
        line = re.search(r"stay where they are\): (.+)", out).group(1)
        done = subprocess.run([SH, "-c", line], cwd=self.repo, env={**os.environ, **self.env}, capture_output=True,
                              text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.onboard("status")[0], 1)
        self.assertIn(self.beside.replace("\\", "/"), "\n".join(self.full()))
        code, out = self.onboard(*FULL)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.features("split", "add", "--single")[0], 0)
        self.assertEqual(before, self.everything(self.repo))
        self.assertIn(self.beside.replace("\\", "/"), self.first()[1])

    def test_the_folder_in_the_project_is_no_answer_on_the_full_card(self):
        code, out = self.onboard("card", "--name", "slug-words", "--specs", self.own)
        self.assertEqual(code, 1, out)
        self.assertIn("the full path keeps its notes outside the project", out)
        code, out = self.onboard(*FULL, "--specs", self.own)
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.lexists(self.own))

    def test_a_small_run_in_a_project_whose_saved_folder_lies_beside(self):
        old = os.path.join(self.side, "tool-specs")
        self.assertEqual(self.link(old)[0], 0)
        self.assertEqual(self.onboard(*SHORT)[0], 0)
        code, out = self.first()
        self.assertEqual(code, 0, out)
        self.assertTrue(named(out, "points.md").startswith(old.replace("\\", "/")), out)
        self.assertFalse(os.path.lexists(self.own))
        code, out = self.onboard("status")
        self.assertIn(old, out)
        self.assertFalse(os.path.lexists(self.beside))


if __name__ == "__main__":
    unittest.main()
