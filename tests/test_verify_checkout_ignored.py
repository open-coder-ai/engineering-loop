"""verify_checkout.py status: what a test run may leave behind, judged by the commit's own .gitignore files only."""
import os
import sys
import unittest

import test_verify_checkout
from helpers import SCRIPTS, SYMLINKS, run_script, write

sys.path.insert(0, SCRIPTS)
import verify_checkout  # noqa: E402

IGNORE = ("*.log\n.coverage\n__pycache__/\n.venv/\nenv/\n.tox/\n*.egg-info/\nnode_modules/\ntarget/\n.env\n"
          "conftest.py\nsitecustomize.py\nphpunit.xml\n*.pth\ngen/\n")


class Ignored(test_verify_checkout.Prepared):
    """A commit whose .gitignore covers what a test run writes."""

    def setUp(self):
        super().setUp()
        write(self.repo, ".gitignore", IGNORE)
        write(self.repo, "sub/.gitignore", "*.tmp\n!keep.tmp\n")
        write(self.repo, "sub/a.py", "x = 1\n")
        self.head = self.commit("ignore")

    def after(self, *paths, text="x\n"):
        """Prepare a checkout, write the paths as a test run would, and return (status code, its output)."""
        code, folder, _, err = self.prepare()
        self.assertEqual(code, 0, err)
        for path in paths:
            write(folder, path, text)
        return self.status(folder)

    def status(self, folder):
        code, out, err = run_script("verify_checkout.py", "status", folder)
        return code, out + err

    def accepted(self, *paths):
        code, out = self.after(*paths)
        self.assertEqual(code, 0, out)

    def refused(self, path, *paths):
        code, out = self.after(path, *paths)
        self.assertEqual(code, 1, out)
        self.assertIn(path, out)

    def test_what_the_commits_gitignore_covers_does_not_discard_the_run(self):
        self.accepted(".coverage", "test.log", "deep/er/run.log", ".venv/lib/x", ".venv/.gitignore", ".tox/x",
                      "pkg.egg-info/PKG-INFO", "node_modules/m/index.js", "target/debug/out", "sub/a.tmp",
                      "gen/_version.py", "gen/__pycache__/_version.cpython-313.pyc")

    def test_a_virtual_environments_own_loader_files_are_accepted(self):
        self.accepted("env/pyvenv.cfg", "env/lib/python3.13/site-packages/distutils-precedence.pth",
                      "env/lib/python3.13/site-packages/pkg/conftest.py", "node_modules/m/.env")

    def test_an_untracked_file_no_tracked_gitignore_covers_is_refused(self):
        self.refused("notes.txt")
        self.refused("sub/keep.tmp")
        self.refused("new/.gitignore")

    def test_a_gitignore_written_during_the_run_covers_nothing(self):
        code, folder, _, _ = self.prepare()
        write(folder, "new/.gitignore", "*\n")
        write(folder, "new/helper.py", "OK = True\n")
        code, out = self.status(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("new/helper.py", out)

    def test_a_tracked_gitignore_changed_during_the_run_is_refused(self):
        code, folder, _, _ = self.prepare()
        write(folder, ".gitignore", IGNORE + "notes.txt\n")
        write(folder, "notes.txt", "x\n")
        code, out = self.status(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("changed tracked file: .gitignore", out)
        self.assertIn("unexpected untracked file: notes.txt", out)

    def test_a_file_hidden_only_by_info_exclude_is_refused(self):
        code, folder, _, _ = self.prepare()
        write(folder, ".git/info/exclude", "helper.py\n")
        write(folder, "helper.py", "OK = True\n")
        code, out = self.status(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("helper.py", out)

    def test_an_ignored_file_that_changes_the_result_is_refused(self):
        for path in (".env", "conftest.py", "sub/conftest.py", "sitecustomize.py", "phpunit.xml", "evil.pth"):
            with self.subTest(path):
                self.refused(path)

    def test_an_ignored_pyc_with_no_source_is_refused(self):
        write(self.repo, ".gitignore", IGNORE + "*.pyc\n")
        self.commit("pyc")
        self.refused("helper.pyc")

    def test_a_repository_with_submodules_is_told_in_one_sentence(self):
        self.assertIsNone(verify_checkout.submodule_refusal(self.repo))
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.head},vendor/lib")
        self.git("commit", "-q", "-m", "a submodule")
        sentence = verify_checkout.submodule_refusal(self.repo)
        self.assertEqual(len(sentence.splitlines()), 1)
        self.assertIn("submodules are not supported", sentence)
        self.assertIn("vendor/lib", sentence)
        code, folder, _, err = self.prepare()
        self.assertEqual((code, folder), (2, None))
        self.assertEqual(err.strip(), f"error: {sentence}")

    def test_an_edit_and_a_moved_head_are_still_refused(self):
        code, folder, _, _ = self.prepare()
        write(folder, "mod.py", "def value():\n    return 2\n")
        code, out = self.status(folder)
        self.assertEqual(code, 1, out)
        self.git("commit", "-q", "-a", "-m", "moved", repo=folder)
        code, out = self.status(folder)
        self.assertEqual(code, 1, out)
        self.assertIn("HEAD moved", out)

    @SYMLINKS
    def test_an_ignored_link_that_leaves_the_folder_is_refused_and_a_venv_interpreter_link_is_not(self):
        for link, target, code_wanted in (("run.log", os.path.join(self.repo, "mod.py"), 1),
                                          ("node_modules/m", self.repo, 1), (".venv/lib64", "lib", 0),
                                          (".venv/bin/python", os.path.realpath(sys.executable), 0),
                                          (".venv/bin/other", os.path.join(self.repo, "mod.py"), 1)):
            with self.subTest(link):
                code, folder, _, _ = self.prepare()
                write(folder, ".venv/pyvenv.cfg", "home = x\n")
                write(folder, ".venv/lib/x", "x\n")
                os.makedirs(os.path.dirname(os.path.join(folder, link)), exist_ok=True)
                os.symlink(target, os.path.join(folder, link))
                code, out = self.status(folder)
                self.assertEqual(code, code_wanted, out)


if __name__ == "__main__":
    unittest.main()
