"""verify_sweep.py: a run's end removes the verify checkouts no record cites, and names any it cannot remove."""
import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import verify_checkout  # noqa: E402
import verify_sweep  # noqa: E402


class Sweep(RepoCase):
    """Real checkouts prepared in a real specs repo's .run/verify."""

    def setUp(self):
        """A repo, a specs repo, a loop home for the checkout record, and a project folder."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.realpath(home.name)})
        patch.start()
        self.addCleanup(patch.stop)
        self.specs, self.folder = self.specs_repo()
        self.parent = os.path.join(self.specs, ".run", "verify")
        os.makedirs(self.parent)

    def checkout(self, repo=None):
        """Prepare one checkout in the specs repo's .run/verify and return its folder."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            verify_checkout.main(["prepare", "--repo", repo or self.repo, "--into", self.parent])
        return next(line[len("checkout: "):] for line in out.getvalue().splitlines() if line.startswith("checkout: "))

    def read_only(self, folder):
        """Clear the write bit of every file under folder, as git does for its object files."""
        for here, _, names in os.walk(folder):
            for name in names:
                os.chmod(os.path.join(here, name), stat.S_IRUSR)

    def sweep(self):
        """Run the sweep as the driver does and return what it could not remove."""
        return verify_sweep.sweep(self.specs, self.folder, self.repo)

    def test_it_removes_every_checkout_the_record_does_not_cite_and_keeps_the_cited_one(self):
        gone = [self.checkout(), self.checkout(), self.checkout()]
        kept = self.checkout()
        write(self.folder, "001-a/verify.md", f"Evidence kept: {kept}\n")
        self.read_only(gone[0])
        self.assertEqual(self.sweep(), [])
        self.assertEqual([os.path.exists(path) for path in gone], [False] * 3)
        self.assertTrue(os.path.isdir(kept))

    def test_a_checkout_named_in_progress_md_with_windows_separators_is_kept(self):
        kept = self.checkout()
        windows = kept.replace("/", "\\")
        write(self.folder, "001-a/.run/progress.md", f"Kept for the person: {windows}\n")
        self.assertEqual(self.sweep(), [])
        self.assertTrue(os.path.isdir(kept))

    def test_a_checkout_that_cannot_be_removed_is_reported_by_path_and_the_rest_still_go(self):
        stuck, other = self.checkout(), self.checkout()
        real = loop_paths.rmtree

        def rmtree(path, ignore_errors=False):
            """Fail for one checkout as a locked file does, remove the others."""
            if os.path.realpath(path) == os.path.realpath(stuck):
                raise PermissionError(13, "Access is denied", path)
            real(path, ignore_errors)

        with mock.patch.object(loop_paths, "rmtree", rmtree):
            left = self.sweep()
        self.assertEqual([(path, "could not be removed" in why) for path, why in left], [(stuck, True)])
        self.assertTrue(os.path.isdir(stuck))
        self.assertFalse(os.path.exists(other))

    def test_run_prints_the_leftover_path_and_returns_a_status_row(self):
        stuck = self.checkout()
        ctx = {"specs": self.specs, "folder": self.folder, "production": self.repo}
        out = io.StringIO()
        with mock.patch.object(loop_paths, "rmtree", side_effect=PermissionError(13, "Access is denied")), \
                contextlib.redirect_stdout(out):
            rows = verify_sweep.run(ctx)
        self.assertEqual([row["path"] for row in rows], [stuck])
        self.assertIn(f"verify checkout NOT removed: {stuck}", out.getvalue())

    def test_a_folder_that_is_no_checkout_the_loop_prepared_is_reported_not_removed(self):
        alien = os.path.join(self.parent, "engineering-loop-verify-abcd1234")
        write(alien, "keep.txt", "k")
        left = self.sweep()
        self.assertEqual([path for path, _ in left], [alien])
        self.assertTrue(os.path.exists(os.path.join(alien, "keep.txt")))

    def test_another_repos_checkout_is_left_to_that_repos_run(self):
        other = RepoCase("run")
        other.setUp()
        self.addCleanup(other.doCleanups)
        theirs = self.checkout(other.repo)
        self.assertEqual(self.sweep(), [])
        self.assertTrue(os.path.isdir(theirs))

    def test_no_verify_folder_is_nothing_to_sweep(self):
        self.assertEqual(verify_sweep.sweep(tempfile.gettempdir(), self.folder, self.repo), [])

    def test_a_locked_file_is_retried_until_it_lets_go(self):
        folder = os.path.join(self.parent, "locked")
        write(folder, "a.txt", "a")
        real, calls = os.unlink, []

        def unlink(path, *args, **kwargs):
            """Refuse the first two tries as a file another process holds open does."""
            calls.append(path)
            if len(calls) <= 2:
                raise PermissionError(13, "The process cannot access the file", str(path))
            real(path, *args, **kwargs)

        with mock.patch("os.unlink", unlink), mock.patch.object(loop_paths.time, "sleep"):
            loop_paths.rmtree(folder)
        self.assertFalse(os.path.exists(folder))


if __name__ == "__main__":
    unittest.main()
