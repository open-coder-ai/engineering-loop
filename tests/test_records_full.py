"""Where the full path keeps its notes: in the project, as a small run does; in the folder a project set up before has; and
beside the project for one of several features."""
import os
import re
import shlex
import subprocess
import unittest

from helpers import SH, run_script, write
from lean_walk import named
from test_onboard_card import INSIDE, Card

SHORT = ("run", "--short", "--no-models", "--git-hooks", "no")
FULL = ("run", "--first-run", "--try-commands", *(word for group in ("explore", "write", "review", "lead")
                                for word in (f"--model-{group}", "m-x")))
SEVERAL = "this step is for notes in a folder beside the project, where a project of several features keeps them"


class Places(Card):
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

    def reserved(self):
        """Reserve a feature of a single split; return its folder."""
        self.assertEqual(self.features("split", "add", "--single")[0], 0)
        code, out = self.features("add", "--name", "slug-words", "--split", "single")
        self.assertEqual(code, 0, out)
        return re.search(r"feature folder: (.+)", out).group(1).strip()

    def everything(self, folder):
        """Return every file below a folder with its bytes."""
        found = {}
        for top, _, files in os.walk(folder):
            for name in files:
                with open(os.path.join(top, name), "rb") as handle:
                    found[os.path.join(top, name)] = handle.read()
        return found

    def test_a_new_setup_for_the_full_path_lies_in_the_project(self):
        text = "\n".join(self.full())
        self.assertIn(f"| My notes: spec, plan, reviews, test results | {INSIDE} |", text)
        code, out = self.onboard(*FULL)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isdir(os.path.join(self.own, ".git")))
        self.assertFalse(os.path.lexists(self.beside))
        folder = self.reserved()
        self.assertTrue(os.path.realpath(folder).startswith(os.path.realpath(self.own) + os.sep))
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")
        self.assertTrue(os.path.isdir(os.path.join(self.home, "witness")))
        os.remove(os.path.join(folder, "claim"))
        code, out, err = run_script("loop_features.py", "list", env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)
        self.assertIn("claim (gone)", err)
        self.assertTrue(os.path.isfile(os.path.join(folder, "claim")))

    def test_the_full_path_goes_on_in_the_folder_of_a_small_run_and_a_small_run_in_its(self):
        self.assertEqual(self.onboard(*SHORT)[0], 0)
        self.assertIn(INSIDE, "\n".join(self.full()))
        code, out, err = run_script("check_settings.py", "check", env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)  # a small run's settings hold every line the full path needs
        self.assertTrue(os.path.realpath(self.reserved()).startswith(os.path.realpath(self.own) + os.sep))
        code, out = self.first(name="other-words")
        self.assertEqual(code, 0, out)
        self.assertTrue(named(out, "points.md").startswith(self.own.replace("\\", "/")), out)
        self.assertFalse(os.path.lexists(self.beside))

    def test_a_project_of_several_features_is_told_to_take_a_folder_beside_and_its_command_works(self):
        self.assertEqual(self.onboard(*FULL)[0], 0)
        before = self.everything(self.own)
        for words in (("split", "add"), ("split", "add", "--name", "release-1"), ("add", "--name", "slug-words"),
                      ("migrate",)):
            code, out = self.features(*words)
            self.assertNotEqual(code, 0, out)
            self.assertIn(SEVERAL, out)
        self.assertEqual({name for name in before if ".git" not in name},
                         {name for name in self.everything(self.own) if ".git" not in name})
        line = re.search(r"stay where they are\): (.+)", out).group(1)
        done = subprocess.run([SH, "-c", line], cwd=self.repo, env={**os.environ, **self.env}, capture_output=True,
                              text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        code, out = self.features("split", "add", "--name", "release-1")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.beside, os.path.basename(self.repo), "release-1", "split.md")))

    def test_a_folder_that_is_gone_and_has_no_copy_is_said_and_not_made_by_a_step(self):
        self.assertEqual(self.onboard(*SHORT)[0], 0)
        subprocess.run([SH, "-c", f"rm -r {shlex.quote(self.own)}"], check=True)
        for words in (("split", "add", "--single"), ("list",)):
            code, out = self.features(*words)
            self.assertNotEqual(code, 0, out)
            self.assertIn("is not there now", out)
        self.assertFalse(os.path.lexists(self.own))

    def test_a_named_folder_outside_is_still_taken(self):
        other = os.path.join(self.side, "tool-specs")
        self.assertIn(f"`{other}`, the folder you named".replace("\\", "/"),
                      "\n".join(self.full("--specs", other)))
        self.assertEqual(self.onboard(*FULL, "--specs", other)[0], 0)
        self.assertTrue(os.path.realpath(self.reserved()).startswith(os.path.realpath(other) + os.sep))
        self.assertFalse(os.path.lexists(self.own))
        self.assertFalse(os.path.exists(os.path.join(self.home, "witness")))

    def test_a_project_whose_saved_folder_lies_beside_keeps_it_on_both_paths(self):
        old = os.path.join(self.side, "tool-specs")
        self.assertEqual(self.link(old)[0], 0)
        self.assertEqual(self.onboard(*FULL)[0], 0)
        self.assertTrue(os.path.realpath(self.reserved()).startswith(os.path.realpath(old) + os.sep))
        code, out = self.first(name="other-words")
        self.assertEqual(code, 0, out)
        self.assertTrue(named(out, "points.md").startswith(old.replace("\\", "/")), out)
        self.assertFalse(os.path.lexists(self.own))
        self.assertFalse(os.path.lexists(self.beside))

    def test_a_strangers_folder_of_that_name_sends_the_full_path_beside(self):
        write(self.repo, ".engineering-loop/theirs.txt", "x\n")
        self.assertIn("that I can't recognise as mine", "\n".join(self.full()))


if __name__ == "__main__":
    unittest.main()
