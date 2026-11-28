"""Tests that verify_checkout.py handles what Windows does: links written as files, HOME beside USERPROFILE."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import verify_checkout  # noqa: E402


class WindowsCheckout(RepoCase):
    """Real repositories and clones; the Windows behaviour is simulated on this platform."""

    def setUp(self):
        """A repository with one module and a loop home of its own."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.parent = os.path.realpath(parent.name)
        write(self.repo, "mod.py", "def value():\n    return 1\n")
        self.head = self.commit("a module")

    def prepare(self):
        """Run prepare in this process into self.parent and return (exit code, stdout)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = verify_checkout.main(["prepare", "--repo", self.repo, "--into", self.parent])
        return code, out.getvalue()

    @SYMLINKS
    def test_links_git_writes_as_plain_files_are_prepared_without_a_traceback(self):
        os.symlink("mod.py", os.path.join(self.repo, "alias.py"))
        os.symlink("../outside.txt", os.path.join(self.repo, "up"))
        self.commit("links")
        real = verify_checkout.git

        def git(folder, *args):
            """Run git as Windows without the symlink privilege does: core.symlinks false."""
            return real(folder, "-c", "core.symlinks=false", *args)

        with mock.patch.object(verify_checkout, "git", git):
            code, out = self.prepare()
        folder = out.splitlines()[0][len("checkout: "):]
        self.assertEqual(code, 0, out)
        for name, target in (("alias.py", "mod.py"), ("up", "../outside.txt")):
            self.assertFalse(os.path.islink(os.path.join(folder, name)), name)
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), target, name)

    def test_a_prepare_that_fails_with_any_error_leaves_no_checkout_behind(self):
        for error in (OSError(4390, "The file or directory is not a reparse point"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__), mock.patch.object(
                    verify_checkout, "refuse_escaping_links", side_effect=error), self.assertRaises(type(error)):
                self.prepare()
            self.assertEqual(os.listdir(self.parent), [])
        with mock.patch.object(verify_checkout, "read_record", side_effect=RuntimeError("boom")), self.assertRaises(
                RuntimeError):
            self.prepare()
        self.assertEqual(os.listdir(self.parent), [])

    def test_clean_refuses_a_folder_holding_home_when_the_home_lookup_names_userprofile(self):
        folder = os.path.join(self.parent, "engineering-loop-verify-abcd1234")
        inner = os.path.join(folder, "home")
        write(inner, "keep.txt", "k")
        write(folder, ".git/engineering-loop-verify-checkout", f"{self.head}\nforged\n")
        with open(os.path.join(self.home, "verify-checkouts.json"), "w", encoding="utf-8") as handle:
            json.dump({"checkouts": {os.path.realpath(folder): {"token": "forged", "repo": self.repo}}}, handle)
        profile = tempfile.TemporaryDirectory()
        self.addCleanup(profile.cleanup)
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": inner, "USERPROFILE": profile.name}), mock.patch(
                "os.path.expanduser", return_value=profile.name), contextlib.redirect_stderr(err), self.assertRaises(
                SystemExit) as stopped:
            verify_checkout.main(["clean", folder])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("your home", err.getvalue())
        self.assertTrue(os.path.exists(os.path.join(inner, "keep.txt")))


if __name__ == "__main__":
    unittest.main()
