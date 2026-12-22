"""verify_checkout.py: a repository with submodules is checked out at the recorded commits and judged the same way."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_verify_checkout
from helpers import SCRIPTS, SYMLINKS, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import verify_checkout_fetch as fetching  # noqa: E402
import verify_checkout_submodules as submodules  # noqa: E402


class Submodules(test_verify_checkout.Prepared):
    """A superproject with vendor/lib, which holds its own submodule deep/leaf."""

    def setUp(self):
        super().setUp()
        self.leaf = self.library({"leaf.py": "LEAF = 1\n"})
        self.lib = self.library({"b.py": "y = 1\n", ".gitignore": "*.cache\n"})
        self.add(self.lib, self.leaf, "deep/leaf")
        self.add(self.repo, self.lib, "vendor/lib")
        self.git("-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init", "--recursive")

    def library(self, files):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        repo = os.path.realpath(folder.name)
        self.git("init", "-q", "-b", "main", repo=repo)
        for name, text in files.items():
            write(repo, name, text)
        self.git("add", "-A", repo=repo)
        self.git("commit", "-q", "-m", "lib", repo=repo)
        return repo

    def add(self, into, lib, path):
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", lib, path, repo=into)
        self.git("commit", "-q", "-m", f"submodule {path}", repo=into)

    def status(self, folder):
        code, out, err = run_script("verify_checkout.py", "status", folder)
        return code, out + err

    def ready(self):
        code, folder, _, err = self.prepare()
        self.assertEqual(code, 0, err)
        return folder

    def read(self, folder, name):
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            return handle.read()

    def test_the_recorded_commits_are_checked_out_with_no_git_folder_and_clean(self):
        write(self.repo, "vendor/lib/b.py", "y = 2  # not committed\n")
        folder = self.ready()
        self.assertEqual(self.read(folder, "vendor/lib/b.py"), "y = 1\n")
        self.assertEqual(self.read(folder, "vendor/lib/deep/leaf/leaf.py"), "LEAF = 1\n")
        self.assertFalse(os.path.exists(os.path.join(folder, "vendor/lib/.git")))
        write(folder, "vendor/lib/__pycache__/b.cpython-313.pyc", "x")
        write(folder, "vendor/lib/x.cache", "x")
        code, out = self.status(folder)
        self.assertEqual(code, 0, out)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)

    def test_a_change_inside_a_submodule_is_named(self):
        for name, path, text in (
                ("edited", "vendor/lib/deep/leaf/leaf.py", "LEAF = 2\n"), ("gone", "vendor/lib/b.py", None),
                ("added", "vendor/lib/helper.py", "x\n"), ("loader", "vendor/lib/conftest.py", "x\n"),
                ("gitignore", "vendor/lib/.gitignore", "*\n")):
            with self.subTest(name):
                folder = self.ready()
                if text is None:
                    os.remove(os.path.join(folder, path))
                else:
                    write(folder, path, text)
                code, out = self.status(folder)
                self.assertEqual(code, 1, out)
                self.assertIn(path, out)

    def test_the_stored_copy_serves_when_the_submodule_folder_is_empty(self):
        self.git("submodule", "deinit", "-q", "--all", "-f")
        folder = self.ready()
        self.assertEqual(self.read(folder, "vendor/lib/deep/leaf/leaf.py"), "LEAF = 1\n")

    def test_a_submodule_with_no_copy_that_cannot_be_fetched_gives_one_sentence(self):
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        self.git("clone", "-q", self.repo, os.path.join(clone.name, "c"))
        self.repo = os.path.realpath(os.path.join(clone.name, "c"))
        code, folder, _, err = self.prepare()
        self.assertEqual((code, folder), (2, None), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("submodule vendor/lib cannot be fetched", err)
        self.assertIn("git submodule update --init --recursive", err)

    def test_nothing_of_a_submodule_runs(self):
        marker = os.path.join(self.home, "ran")
        copy = os.path.join(self.repo, "vendor/lib")
        for key in ("core.fsmonitor", "filter.f.smudge"):
            self.git("config", key, f"touch {marker}", repo=copy)
        self.ready()
        self.assertFalse(os.path.exists(marker))

    @SYMLINKS
    def test_a_submodule_link_that_leaves_the_checkout_is_refused(self):
        os.symlink("../../../../outside", os.path.join(self.lib, "out"))
        self.git("add", "-A", repo=self.lib)
        self.git("commit", "-q", "-m", "link", repo=self.lib)
        copy = os.path.join(self.repo, "vendor/lib")
        self.git("-c", "protocol.file.allow=always", "pull", "-q", "origin", "main", repo=copy)
        self.commit("bump")
        code, folder, _, err = self.prepare()
        self.assertEqual((code, folder), (2, None), err)
        self.assertIn("leaves the checkout", err)

    def test_a_tree_entry_that_would_write_outside_the_submodule_is_refused(self):
        for name in ("..", ".git", ".GIT", "a/../../b", "git~1", ".git. "):
            with self.subTest(name):
                self.assertFalse(submodules.safe_path(name))
        self.assertTrue(submodules.safe_path("src/.gitignore"))

    @SYMLINKS
    def test_a_crafted_tree_cannot_write_through_one_of_its_links(self):
        with tempfile.TemporaryDirectory() as target, tempfile.TemporaryDirectory() as outside:
            os.makedirs(os.path.join(target, "sub"))
            os.symlink(outside, os.path.join(target, "sub", "a"))
            with self.assertRaises(SystemExit):
                submodules.make_links(target, [("sub/a/b", b"x")])
            self.assertEqual(os.listdir(outside), [])

    def test_only_an_https_or_ssh_address_is_fetched(self):
        base = "https://host.example/org/top.git"
        self.assertEqual(fetching.address("../lib.git", base), "https://host.example/org/lib.git")
        self.assertEqual(fetching.address("../lib", "git@host.example:org/top"), "git@host.example:org/lib")
        for url in ("ssh://host.example/x", "git@host.example:x/y"):
            self.assertEqual(fetching.address(url, base), url)
        for url in ("/srv/x", "file:///srv/x", "ext::program x", "http://host.example/x", "git://host.example/x",
                    "-oProxyCommand=x", "../x", ""):
            with self.subTest(url):
                self.assertIsNone(fetching.address(url, "/srv/top"))

    def test_the_fetch_asks_nobody_and_brings_the_recorded_commit(self):
        sha = self.git("rev-parse", "HEAD", repo=self.leaf)
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {"GIT_ASKPASS": "/bin/echo"}):
            loop_paths.trust_local(self.leaf)
            self.assertTrue(fetching.fetch(self.leaf, sha, folder))
            kept = subprocess.run(["git", "-C", folder, "cat-file", "-t", sha], capture_output=True, text=True)
            self.assertEqual(kept.stdout.strip(), "commit")
        env = fetching.quiet_environment()
        self.assertEqual((env["GIT_TERMINAL_PROMPT"], env["GIT_ASKPASS"], env["SSH_ASKPASS"]), ("0", "", ""))
        self.assertIn("BatchMode=yes", env["GIT_SSH_COMMAND"])


if __name__ == "__main__":
    unittest.main()
