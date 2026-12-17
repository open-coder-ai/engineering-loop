"""Tests for the second security round of audit A4: braces, substitutions and globs above the specs repo."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from test_state_integrity import StateGateBase

import gate_folders  # noqa: E402


class Braces(unittest.TestCase):
    """Brace words are expanded as bash expands them: comma lists, sequences, nested, never ${...}."""

    def test_lists_sequences_and_nesting(self):
        self.assertEqual(gate_folders.braces("src/{a,b}.py"), ["src/a.py", "src/b.py"])
        self.assertEqual(gate_folders.braces("proj{ect,x}/"), ["project/", "projx/"])
        self.assertEqual(gate_folders.braces("{1..3}"), ["1", "2", "3"])
        self.assertEqual(gate_folders.braces("{a..c..2}"), ["a", "c"])
        self.assertEqual(gate_folders.braces("x{a,{b,c}}y"), ["xay", "xby", "xcy"])
        self.assertEqual(gate_folders.braces("{,.}x"), ["x", ".x"])

    def test_words_bash_keeps_whole_stay_whole(self):
        for word in ("{a}", "${HOME}", "a{b", "a}b", "{}", "{1..x}"):
            with self.subTest(word=word):
                self.assertEqual(gate_folders.braces(word), [word])

    def test_a_large_expansion_is_bounded(self):
        self.assertEqual(len(gate_folders.braces("{1..9}" * 6)), gate_folders.GLOB_LIMIT)


class BuiltWords(StateGateBase):
    """A word built by braces or a substitution reaches the run's files from its literal start."""

    def test_braces_and_substitutions_into_the_project_folder_are_refused(self):
        f = self.folder
        for command in (f"cp {{/etc/hostname,{f}/project/status.json}}", f"cp /etc/hostname {f}/proj{{ect,x}}/",
                        f"cp /etc/hostname {f}/project/$(echo status.json)",
                        f"cp /etc/hostname {f}/project/`echo status.json`", f"rm -f {f}/{{project,x}}/status.json"):
            for cwd in (self.repo, self.specs):
                with self.subTest(command=command, cwd=cwd):
                    self.assertTrue(self.state_refused(command, cwd), command)

    def test_ordinary_braces_and_copying_out_stay_silent(self):
        os.makedirs(os.path.join(self.repo, "build"), exist_ok=True)
        for command in ("cp src/{a,b}.py build/", "mkdir -p build/{x,y}", "rm -f build/{a,b}.o",
                        f"cp {self.inner}/`echo status.json` /tmp/copy.json", "cp x build/$(date +%s).log"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command), [], command)


class GlobsAboveTheSpecsRepo(StateGateBase):
    """A glob in a folder above both repos reaches every run the production repo knows, from either repo."""

    def code(self):
        """Return a folder holding the production repo and the specs repo, as ~/code does."""
        code = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, code, True)
        os.symlink(self.repo, os.path.join(code, "app"))
        os.symlink(self.specs, os.path.join(code, "specs"))
        return code

    def test_a_glob_above_both_repos_is_refused_from_either(self):
        code = self.code()
        for command in (f"rm -rf {code}/*", f"rm -rf {code}/sp*", "rm -rf ~/*", f"mv {code}/s* /tmp/gone"):
            for cwd in (self.repo, self.specs):
                with self.subTest(command=command, cwd=cwd), mock.patch.dict(os.environ, {"HOME": code, "USERPROFILE": code}):
                    self.assertTrue(self.state_refused(command, cwd), command)

    def test_a_glob_that_misses_the_specs_repo_stays_silent(self):
        code = self.code()
        os.makedirs(os.path.join(code, "other"))
        for command in (f"rm -rf {code}/o*", f"rm -rf {code}/app/build/*"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command), [], command)


if __name__ == "__main__":
    unittest.main()
