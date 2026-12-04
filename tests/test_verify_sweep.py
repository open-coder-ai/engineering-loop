"""verify_sweep.py: a run's end removes the verify checkouts no record cites, and names any it cannot remove."""
import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, write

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

    def test_an_unreadable_checkout_record_keeps_every_checkout_and_is_reported_not_an_exit(self):
        """C7: read_record ends with stop() (SystemExit); finish must reach its save, so the sweep reports instead."""
        kept = self.checkout()
        write(loop_paths.home(), verify_checkout.RECORD, "not json")
        left = self.sweep()
        self.assertEqual([path for path, _ in left], [self.parent])
        self.assertIn("unreadable", left[0][1])
        self.assertTrue(os.path.isdir(kept))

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

    def test_a_citation_in_upper_case_wrapped_across_lines_or_by_its_id_alone_keeps_the_checkout(self):
        spellings = (lambda name, path: path.upper(), lambda name, path: name[:20] + "\n  " + name[20:],
                     lambda name, path: name[:-4] + "-\n" + name[-4:], lambda name, path: name[-8:],
                     lambda name, path: path.replace("/", "\\"))
        for number, spell in enumerate(spellings):
            kept = self.checkout()
            write(self.folder, "001-a/verify.md", f"Evidence: {spell(os.path.basename(kept), kept)} (kept)\n")
            self.assertEqual(self.sweep(), [], number)
            self.assertTrue(os.path.isdir(kept), number)
            os.remove(os.path.join(self.folder, "001-a", "verify.md"))
            self.assertEqual(self.sweep(), [])
            self.assertFalse(os.path.exists(kept), number)

    def test_a_crash_while_removing_is_a_reported_checkout_not_a_crash(self):
        stuck = self.checkout()
        with mock.patch.object(verify_checkout, "clean", side_effect=ValueError("path is on mount 'C:'")):
            left = self.sweep()
        self.assertEqual([(path, "ValueError" in why) for path, why in left], [(stuck, True)])
        self.assertTrue(os.path.isdir(stuck))

    @SYMLINKS
    def test_the_read_only_handler_touches_only_paths_inside_the_tree(self):
        outside = os.path.join(self.parent, "outside.txt")
        write(self.parent, "outside.txt", "keep")
        os.chmod(outside, stat.S_IRUSR)
        mode = stat.S_IMODE(os.stat(outside).st_mode)  # 0o400 here; Windows reports a read-only file as 0o444
        tree = os.path.join(self.parent, "tree")
        write(tree, "sub/a.txt", "a")
        os.symlink(outside, os.path.join(tree, "link"))
        real, refused, touched = os.unlink, [], []

        def unlink(path, *args, **kwargs):
            """Refuse a.txt once, as Windows refuses a read-only file, until the handler has run."""
            if str(path).endswith("a.txt") and not refused:
                refused.append(path)
                raise PermissionError(13, "Access is denied", str(path))
            real(path, *args, **kwargs)

        writable = loop_paths._writable
        with mock.patch("os.unlink", unlink), mock.patch.object(
                loop_paths, "_writable", lambda path: touched.append(path) or writable(path)):
            loop_paths.rmtree(tree)
        self.assertEqual((len(refused), os.path.exists(tree)), (1, False))
        self.assertTrue(touched)
        self.assertTrue(all(os.path.realpath(path).startswith(os.path.realpath(tree)) for path in touched), touched)
        self.assertEqual((os.path.exists(outside), stat.S_IMODE(os.stat(outside).st_mode)), (True, mode))

    def test_an_evidence_file_that_cannot_be_read_keeps_every_checkout_and_reports_each(self):
        cited, other = self.checkout(), self.checkout()
        write(self.folder, "001-a/verify.md", f"Evidence kept: {cited}\n")
        write(self.folder, "002-b/verify.md", "No checkout named here.\n")
        unreadable, real = os.path.join(self.folder, "001-a", "verify.md"), open

        def refuse(path, *args, **kwargs):
            """Refuse one evidence file as a file without read permission does."""
            if os.path.realpath(str(path)) == os.path.realpath(unreadable):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, *args, **kwargs)

        ctx = {"specs": self.specs, "folder": self.folder, "production": self.repo}
        out = io.StringIO()
        with mock.patch("builtins.open", refuse), contextlib.redirect_stdout(out):
            rows = verify_sweep.run(ctx)
        self.assertEqual(sorted(row["path"] for row in rows), sorted([cited, other]))
        self.assertTrue(all(unreadable in row["reason"] for row in rows), rows)
        self.assertEqual((os.path.isdir(cited), os.path.isdir(other)), (True, True))
        self.assertIn(f"verify checkout NOT removed: {other}", out.getvalue())
        self.assertEqual(self.sweep(), [])
        self.assertEqual((os.path.isdir(cited), os.path.exists(other)), (True, False))

    def test_an_item_folder_that_cannot_be_listed_keeps_every_checkout_and_is_named(self):
        cited, other = self.checkout(), self.checkout()
        write(self.folder, "001-a/verify.md", f"Evidence kept: {cited}\n")
        write(self.folder, "002-b/.run/progress.md", "nothing named\n")
        for hidden in (os.path.join(self.folder, "001-a"), os.path.join(self.folder, "002-b", ".run"), self.folder):
            def refusing(real, hidden=hidden):
                """Return real, refusing one folder as a folder at mode 000 refuses a user who cannot read it."""
                def call(path=".", *args, **kwargs):
                    if isinstance(path, str) and os.path.realpath(path) == os.path.realpath(hidden):
                        raise PermissionError(13, "Permission denied", path)
                    return real(path, *args, **kwargs)
                return call

            with mock.patch("os.listdir", refusing(os.listdir)), mock.patch("os.scandir", refusing(os.scandir)):
                left = self.sweep()
            self.assertEqual(sorted(path for path, _ in left), sorted([cited, other]), hidden)
            self.assertTrue(all(hidden in why for _, why in left), (hidden, left))
            self.assertEqual((os.path.isdir(cited), os.path.isdir(other)), (True, True), hidden)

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
