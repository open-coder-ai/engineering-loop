"""The specs-repo snapshot on Windows: every name below an open folder is opened as itself and never through a link.

Real Windows calls run only on Windows (the classes marked so are skipped elsewhere); everywhere else the same checks
run on a fake kernel (win_fakes) that stands a symlink in for a reparse point, so a swapped-in link, a name that reaches
another file, a folder that moved and a pipe are refused on Linux and macOS too, and one full snapshot (git status, add
and commit through the loop) runs on the Windows calls."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, allow_remote, run_script, write
from win_fakes import FakeKernel
import test_loop_paths as base

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import loop_paths_below  # noqa: E402
import loop_paths_files  # noqa: E402
import loop_paths_win as win  # noqa: E402

WINDOWS = unittest.skipUnless(os.name == "nt", "real Windows calls run only on Windows")
POSIX = unittest.skipIf(os.name == "nt", "the fake kernel stands on POSIX paths")


class RemoveTree(unittest.TestCase):
    """A private folder holding read-only object files (git's on Windows) is deleted whole."""

    def test_remove_private_deletes_a_tree_with_read_only_files_and_follows_no_link(self):
        top = tempfile.mkdtemp()
        outside = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, outside, True)
        write(top, "objects/ab/cdef", "x\n")
        write(outside, "keep", "kept\n")
        os.chmod(os.path.join(top, "objects", "ab", "cdef"), 0o400)
        os.chmod(os.path.join(top, "objects", "ab"), 0o500)
        loop_paths.remove_private(top)
        self.assertFalse(os.path.lexists(top))
        self.assertTrue(os.path.exists(os.path.join(outside, "keep")))


class Names(unittest.TestCase):
    """A name below a folder is one Windows opens as itself."""

    def test_the_names_of_a_git_folder_pass(self):
        for name in ("HEAD", "index", "packed-refs", "sharedindex." + "a" * 40, "pack-" + "b" * 40 + ".pack", "ab",
                     "feature_x", "x.y", ".loop-0123456789"):
            self.assertTrue(win.plain_name(name), name)

    def test_a_name_that_reaches_another_file_is_refused(self):
        for name in ("", ".", "..", "a/b", "a\\b", "HEAD:stream", "HEAD::$DATA", "HEAD.", "HEAD ", "con", "NUL", "Com1",
                     "lpt9.txt", "aux.ref", "a*", "a?", "a<b", 'a"b', "a|b", "a\x00b", "a\tb", "CONIN$"):
            self.assertFalse(win.plain_name(name), repr(name))

    def test_a_long_path_gets_the_extended_form_and_a_share_the_unc_one(self):
        deep = "C:\\" + "\\".join(["folder" * 10] * 8)
        if os.name == "nt":
            self.assertTrue(win.extended(deep).startswith("\\\\?\\C:\\"))
            self.assertTrue(win.extended("\\\\server\\share\\x").startswith("\\\\?\\UNC\\server\\share"))
        self.assertEqual(win.extended("\\\\?\\C:\\a"), "\\\\?\\C:\\a")

    def test_a_device_namespace_path_is_returned_as_written_not_made_a_share_on_a_server_named_dot(self):
        self.assertEqual(win.extended("\\\\.\\C:\\work\\specs"), "\\\\.\\C:\\work\\specs")

    def test_a_specs_repo_at_a_drive_root_contains_its_own_git_folder(self):
        """L4 finding 6: the root already ends in the separator, so a second one is not added before comparing."""
        with mock.patch.object(loop_paths_files.os, "sep", "\\"):
            self.assertTrue(loop_paths_files.within("D:\\.git", "D:\\", windows=False))
            self.assertTrue(loop_paths_files.within("D:\\", "D:\\", windows=False))
            self.assertTrue(loop_paths_files.within("D:\\specs\\.git", "D:\\specs", windows=False))
            self.assertFalse(loop_paths_files.within("D:\\specs-other\\.git", "D:\\specs", windows=False))
            self.assertFalse(loop_paths_files.within("E:\\.git", "D:\\", windows=False))

    def test_a_filesystem_root_contains_what_is_below_it(self):
        self.assertTrue(loop_paths_files.within("/specs/.git", "/", windows=False))
        self.assertFalse(loop_paths_files.within("/specs-other/.git", "/specs", windows=False))


@POSIX
class Kernels(unittest.TestCase):
    """A folder held open and the checks on what is opened below it, on the fake kernel."""

    def setUp(self):
        """Make a folder with a file and a subfolder, and hold it through the Windows calls on the fake kernel."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = os.path.realpath(folder.name)
        self.kernel = FakeKernel()
        self.impl = win.Windows(self.kernel)
        write(self.top, "HEAD", "ref: refs/heads/main\n")
        os.makedirs(os.path.join(self.top, "refs", "heads"))
        self.folder = self.impl.open_dir(self.top)
        self.addCleanup(self.impl.close, self.folder)

    def test_a_file_and_a_folder_open_as_themselves(self):
        child = self.impl.open_child_dir(self.folder, "refs")
        self.addCleanup(self.impl.close, child)
        self.assertEqual(sorted(self.impl.listdir(self.folder)), ["HEAD", "refs"])
        descriptor = self.impl.open_file(self.folder, "HEAD", os.O_RDONLY)
        try:
            self.assertEqual(os.read(descriptor, 100), b"ref: refs/heads/main\n")
        finally:
            self.impl.close(descriptor)

    def test_a_name_is_opened_as_a_reparse_point_never_followed(self):
        self.impl.close(self.impl.open_child_dir(self.folder, "refs"))
        self.impl.close(self.impl.open_file(self.folder, "HEAD", os.O_RDONLY))
        for opened in self.kernel.opened[1:]:
            self.assertTrue(opened[4] & win.OPEN_REPARSE_POINT, opened)

    def test_the_folder_is_held_without_the_share_that_lets_it_be_renamed_or_deleted(self):
        for opened in self.kernel.opened:
            self.assertFalse(opened[2] & win.SHARE_DELETE, opened)

    @SYMLINKS
    @POSIX
    def test_a_link_swapped_in_for_a_folder_is_refused(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, outside)
        os.symlink(outside, os.path.join(self.top, "linked"))
        with self.assertRaises(OSError) as caught:
            self.impl.open_child_dir(self.folder, "linked")
        self.assertIn("link", str(caught.exception))

    @SYMLINKS
    @POSIX
    def test_a_link_swapped_in_for_a_file_is_refused_and_read_nothing(self):
        outside = write(tempfile.mkdtemp(), "secret", "outside\n")
        self.addCleanup(os.rmdir, os.path.dirname(outside))
        self.addCleanup(os.remove, outside)
        os.symlink(outside, os.path.join(self.top, "index"))
        with self.assertRaises(OSError):
            self.impl.open_file(self.folder, "index", os.O_RDONLY)
        self.assertEqual(self.impl.lstat(self.folder, "index").st_mode & 0o170000, 0o120000)  # it reads as a link

    @SYMLINKS
    @POSIX
    def test_a_link_inside_the_git_folder_stops_the_walk(self):
        os.symlink(self.top, os.path.join(self.top, "refs", "heads", "loop"))
        with self.assertRaises(loop_paths.NotSet) as caught:
            self.in_snapshot(lambda: list(loop_paths.walk_below(self.impl.open_child_dir(self.folder, "refs"), "refs",
                                                                "refs/")))
        self.assertIn("link", str(caught.exception))

    def in_snapshot(self, call):
        """Run call with the Windows calls on the fake kernel in place of the system's."""
        with mock.patch.object(loop_paths_below, "IMPL", self.impl):
            return call()

    def test_a_name_that_reaches_another_file_by_its_short_name_is_refused(self):
        write(self.top, "LONGNAME.ref", "x\n")
        self.kernel.aliases[os.path.join(self.top, "LONGNAME.ref")] = os.path.join(self.top, "LONGNA~1.REF")
        with self.assertRaises(OSError) as caught:
            self.impl.open_file(self.folder, "LONGNAME.ref", os.O_RDONLY)
        self.assertIn("another place", str(caught.exception))
        self.assertEqual(len(self.kernel.closed), len(self.kernel.opened) - 1)  # the refused handle was closed

    def test_a_folder_that_moved_while_held_refuses_every_name_below_it(self):
        self.kernel.moved.add(self.top)
        for call in (lambda: self.impl.open_file(self.folder, "HEAD", os.O_RDONLY),
                     lambda: self.impl.open_child_dir(self.folder, "refs"), lambda: self.impl.listdir(self.folder),
                     lambda: self.impl.lstat(self.folder, "HEAD"), lambda: self.impl.mkdir(self.folder, "x"),
                     lambda: self.impl.unlink(self.folder, "HEAD"), lambda: self.impl.rename(self.folder, "HEAD", "y")):
            with self.assertRaises(OSError) as caught:
                call()
            self.assertIn("moved", str(caught.exception))
        self.assertEqual(sorted(os.listdir(self.top)), ["HEAD", "refs"])  # nothing was changed

    def test_a_name_changed_between_listing_and_opening_is_refused_not_followed(self):
        names = self.impl.listdir(self.folder)
        self.assertIn("HEAD", names)
        os.remove(os.path.join(self.top, "HEAD"))
        os.makedirs(os.path.join(self.top, "HEAD"))  # the file became a folder after it was listed
        with self.assertRaises(OSError):
            self.impl.open_file(self.folder, "HEAD", os.O_RDONLY)
        os.rmdir(os.path.join(self.top, "HEAD"))
        with self.assertRaises(FileNotFoundError):  # gone: the walk skips it as on POSIX
            self.impl.open_file(self.folder, "HEAD", os.O_RDONLY)

    def test_a_pipe_is_not_a_disk_file(self):
        class Piped(FakeKernel):
            def info(self, handle):
                return (0, 3) if os.path.isfile(handle.path) else super().info(handle)
        impl = win.Windows(Piped())
        with self.assertRaises(OSError) as caught:
            impl.open_file(impl.open_dir(self.top), "HEAD", os.O_RDONLY)
        self.assertIn("not a disk file", str(caught.exception))

    def test_a_file_is_created_once_and_never_over_another(self):
        descriptor = self.impl.open_file(self.folder, "new", loop_paths_below.CREATE_FLAGS, 0o600)
        os.write(descriptor, b"data")
        self.impl.close(descriptor)
        with open(os.path.join(self.top, "new"), "rb") as handle:
            self.assertEqual(handle.read(), b"data")
        with self.assertRaises(FileExistsError):
            self.impl.open_file(self.folder, "new", loop_paths_below.CREATE_FLAGS, 0o600)

    def test_a_read_only_object_is_asked_for_read_only(self):
        self.impl.close(self.impl.open_file(self.folder, "object", loop_paths_below.CREATE_FLAGS, 0o444))
        self.assertEqual(self.kernel.opened[-1][4] & 0x1, win.READONLY)

    def test_make_rename_and_remove_go_through_the_held_folder(self):
        self.impl.mkdir(self.folder, "made", 0o700)
        descriptor = self.impl.open_file(self.folder, "a", loop_paths_below.CREATE_FLAGS, 0o644)
        self.impl.close(descriptor)
        self.impl.rename(self.folder, "a", "b")
        self.assertEqual(sorted(os.listdir(self.top)), ["HEAD", "b", "made", "refs"])
        self.impl.unlink(self.folder, "b")
        self.impl.rmdir(self.folder, "made")
        self.assertEqual(sorted(os.listdir(self.top)), ["HEAD", "refs"])

    def test_a_read_only_file_is_removed_through_its_handle_and_no_name_is_made_writable(self):
        path = write(self.top, "object", "x\n")
        os.chmod(path, 0o400)
        with mock.patch.object(os, "chmod", side_effect=AssertionError("the name was made writable by its path")):
            self.impl.unlink(self.folder, "object")
        self.assertEqual(self.kernel.removed, [path])
        self.assertFalse(os.path.lexists(path))

    def test_a_file_link_goes_itself_and_a_folder_is_not_removed_as_a_file(self):
        outside = write(tempfile.mkdtemp(), "kept", "x\n")
        self.addCleanup(os.rmdir, os.path.dirname(outside))
        self.addCleanup(os.remove, outside)
        try:
            os.symlink(outside, os.path.join(self.top, "linked"))
        except OSError:
            self.skipTest("this account cannot make symbolic links")
        self.impl.unlink(self.folder, "linked")
        self.assertFalse(os.path.lexists(os.path.join(self.top, "linked")))
        self.assertTrue(os.path.exists(outside))
        with self.assertRaises(IsADirectoryError):
            self.impl.unlink(self.folder, "refs")
        self.assertTrue(os.path.isdir(os.path.join(self.top, "refs")))

    def test_a_name_that_reaches_another_place_is_not_removed(self):
        path = write(self.top, "victim", "x\n")
        self.kernel.aliases[path] = os.path.join(self.top, "elsewhere")
        with self.assertRaises(OSError):
            self.impl.unlink(self.folder, "victim")
        self.assertTrue(os.path.exists(path))

    def test_a_file_this_call_made_and_the_check_then_refused_is_not_left_behind(self):
        path = os.path.join(self.top, "made")
        self.kernel.aliases[path] = os.path.join(self.top, "elsewhere")
        with self.assertRaises(OSError):
            self.impl.open_file(self.folder, "made", loop_paths_below.CREATE_FLAGS, 0o600)
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(self.kernel.removed, [path])
        self.impl.close(self.impl.open_file(self.folder, "fine", loop_paths_below.CREATE_FLAGS, 0o600))
        self.assertTrue(os.path.exists(os.path.join(self.top, "fine")))

    def test_a_name_that_is_not_there_reads_as_missing_never_as_a_link(self):
        with self.assertRaises(FileNotFoundError):
            self.impl.lstat(self.folder, "nothing")
        self.assertEqual(self.impl.lstat(self.folder, "HEAD").st_mode & 0o170000, 0o100000)

    def test_the_real_kernel_declares_the_attribute_call_as_unsigned(self):
        """GetFileAttributesW answers 0xFFFFFFFF for a name that is not there; the default int type would read -1,
        every bit set, as a reparse point (the Windows run lost every object that way)."""
        import ast
        with open(win.Kernel.__init__.__code__.co_filename, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("GetFileAttributesW.restype = wintypes.DWORD", text)
        ast.parse(text)

    def test_a_long_path_below_the_old_limit_opens(self):
        deep = self.top
        for _ in range(12):
            deep = os.path.join(deep, "d" * 30)
        try:
            os.makedirs(deep)
        except OSError:
            self.skipTest("this system cannot make a path this long")
        held = self.impl.open_dir(deep)
        self.addCleanup(self.impl.close, held)
        write(deep, "HEAD", "x\n")
        self.impl.close(self.impl.open_file(held, "HEAD", os.O_RDONLY))


@POSIX
class CreatedModes(unittest.TestCase):
    """A file the snapshot creates is opened at 0600 and then given the asked mode, never write for group or other."""

    def test_a_created_file_keeps_its_read_bits_and_never_gains_write_for_group_or_other(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        old = os.umask(0)  # no umask to hide a wide mode
        self.addCleanup(os.umask, old)
        held = loop_paths_below.open_dir(folder)
        self.addCleanup(loop_paths_below.close, held)
        for name, asked, expected in (("ref", 0o644, 0o644), ("object", 0o444, 0o444), ("wide", 0o777, 0o755),
                                      ("private", 0o600, 0o600)):
            loop_paths_below.close(loop_paths_below.open_file(held, name, loop_paths_below.CREATE_FLAGS, asked))
            self.assertEqual(os.stat(os.path.join(folder, name)).st_mode & 0o777, expected, name)

    def test_a_file_opened_for_reading_is_not_changed(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder, True)
        path = write(folder, "f", "x\n")
        os.chmod(path, 0o600)
        held = loop_paths_below.open_dir(folder)
        self.addCleanup(loop_paths_below.close, held)
        loop_paths_below.close(loop_paths_below.open_file(held, "f", loop_paths_below.READ_FLAGS))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)


@POSIX
class SnapshotOnTheWindowsCalls(base.SharedIndexAndSparse):
    """The snapshot's own tests, run again on the Windows calls (fake kernel): git runs in a specs repo through the
    loop and its changes reach the real git folder, as on POSIX."""

    def setUp(self):
        """Put the Windows calls in place of the system's before the first look at the repository."""
        super().setUp()
        self.kernel = FakeKernel()
        patch = mock.patch.object(loop_paths_below, "IMPL", win.Windows(self.kernel))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_commit_made_through_the_loop_is_the_real_repositorys_own(self):
        write(self.specs, "one.txt", "changed\n")
        self.assertEqual(self.run_git("add", "one.txt").returncode, 0)
        done = self.run_git("-c", "user.name=A", "-c", "user.email=a@example.invalid", "commit", "-q", "-m", "m")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.git("log", "--format=%s", "-1", repo=self.specs), "m")
        self.assertEqual(self.git("fsck", "--no-dangling", repo=self.specs), "")
        self.assertTrue(self.kernel.opened)  # the snapshot did go through the Windows calls
        folders = [opened for opened in self.kernel.opened if opened[4] & win.BACKUP_SEMANTICS]
        self.assertEqual(len(self.kernel.closed), len(folders))  # and let go of every folder it held (files are fds)

    @SYMLINKS
    def test_a_link_planted_in_the_refs_stops_git_and_runs_nothing(self):
        os.symlink(self.specs, os.path.join(self.folder, "refs", "heads", "loop"))
        with self.assertRaises(loop_paths.NotSet) as caught:
            self.run_git("status", "--porcelain")
        self.assertIn("link", str(caught.exception))
        self.assertEqual(loop_paths.SNAPSHOTS, {})


@WINDOWS
class RealWindows(unittest.TestCase):
    """The real kernel calls (run by the Windows CI job): a junction and a symlink are refused, a long path opens."""

    def setUp(self):
        """Hold a temporary folder through the real calls."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = os.path.realpath(folder.name)
        self.impl = win.Windows(win.Kernel())
        self.folder = self.impl.open_dir(self.top)
        self.addCleanup(self.impl.close, self.folder)

    def test_a_read_only_file_is_removed_and_a_file_made_by_the_check_is_not_kept(self):
        path = write(self.top, "object", "x\n")
        os.chmod(path, 0o400)
        self.impl.unlink(self.folder, "object")
        self.assertFalse(os.path.lexists(path))
        self.impl.close(self.impl.open_file(self.folder, "object2", loop_paths_below.CREATE_FLAGS, 0o444))
        self.impl.unlink(self.folder, "object2")
        self.assertEqual(os.listdir(self.top), [])

    def junction(self, name, target):
        """Make a junction (no privilege needed) and return its path."""
        import subprocess
        path = os.path.join(self.top, name)
        subprocess.run(["cmd", "/c", "mklink", "/J", path, target], check=True, capture_output=True)
        return path

    def test_a_junction_is_refused_as_a_folder_and_reads_as_a_link(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, outside)
        self.junction("linked", outside)
        with self.assertRaises(OSError):
            self.impl.open_child_dir(self.folder, "linked")
        self.assertEqual(self.impl.lstat(self.folder, "linked").st_mode & 0o170000, 0o120000)
        self.impl.unlink(self.folder, "linked")
        self.assertTrue(os.path.isdir(outside))  # the target was not touched

    def test_a_junction_swapped_in_after_the_listing_is_refused(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, outside, True)
        write(outside, "HEAD", "outside\n")
        os.makedirs(os.path.join(self.top, "refs"))
        self.assertEqual(self.impl.listdir(self.folder), ["refs"])
        os.rmdir(os.path.join(self.top, "refs"))
        self.junction("refs", outside)
        with self.assertRaises(OSError):
            self.impl.open_child_dir(self.folder, "refs")

    def test_a_file_symlink_is_refused(self):
        outside = write(tempfile.mkdtemp(), "secret", "outside\n")
        self.addCleanup(os.rmdir, os.path.dirname(outside))
        self.addCleanup(os.remove, outside)
        try:
            os.symlink(outside, os.path.join(self.top, "index"))
        except OSError:
            self.skipTest("this account cannot make symbolic links")
        with self.assertRaises(OSError):
            self.impl.open_file(self.folder, "index", os.O_RDONLY)

    def short_name_of(self, path):
        """Return the 8.3 name the volume gave this file, or None when it has none (8.3 names are off there)."""
        import ctypes
        size = ctypes.windll.kernel32.GetShortPathNameW(path, None, 0)
        if not size:
            return None
        buffer = ctypes.create_unicode_buffer(size)
        ctypes.windll.kernel32.GetShortPathNameW(path, buffer, size)
        short = os.path.basename(buffer.value)
        return short if short.lower() != os.path.basename(path).lower() else None

    def test_a_short_name_and_a_stream_are_refused(self):
        """The refusal must be the one for a name that reaches another place, not a file that does not exist."""
        import errno
        path = write(self.top, "A long file name.txt", "x\n")
        short = self.short_name_of(path)
        if short is None:
            self.skipTest("this volume makes no 8.3 names, so there is no short name to open")
        self.assertTrue(os.path.exists(os.path.join(self.top, short)), short)
        with self.assertRaises(OSError) as refused:
            self.impl.open_file(self.folder, short, os.O_RDONLY)
        self.assertEqual((refused.exception.errno, refused.exception.strerror),
                         (errno.EACCES, "the name reaches another place"))
        with self.assertRaises(OSError) as refused:
            self.impl.open_file(self.folder, "A long file name.txt:stream", os.O_RDONLY)
        self.assertNotEqual(refused.exception.errno, errno.ENOENT)

    def test_a_path_over_the_old_limit_opens_and_reads(self):
        deep = self.top
        for _ in range(12):
            deep = os.path.join(deep, "d" * 30)
        os.makedirs(win.extended(deep))
        held = self.impl.open_dir(deep)
        self.addCleanup(self.impl.close, held)
        with open(win.extended(os.path.join(deep, "HEAD")), "wb") as handle:
            handle.write(b"x\n")
        descriptor = self.impl.open_file(held, "HEAD", os.O_RDONLY)
        self.assertEqual(os.read(descriptor, 10), b"x\n")
        self.impl.close(descriptor)

    def test_a_folder_held_open_cannot_be_renamed(self):
        with self.assertRaises(OSError):
            os.rename(self.top, self.top + "-moved")


@WINDOWS
class SetInitOnWindows(RepoCase):
    """`loop_paths.py set --specs <folder> --init`, an identity check, a settings commit and a push to a local bare
    remote, end to end through the real calls (the plan's acceptance sequence)."""

    def paths(self, *args, env=None):
        """Run loop_paths.py for the production repo; every call shares one loop home."""
        if not hasattr(self, "home"):
            self.home = tempfile.mkdtemp()
            self.addCleanup(__import__("shutil").rmtree, self.home, True)
            patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": ""})
            patch.start()  # the loop's git run in this process sees the same home as the script
            self.addCleanup(patch.stop)
        return run_script("loop_paths.py", *args, "--repo", self.repo,
                          env={"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": "", **(env or {})})

    def test_set_init_identity_commit_and_push(self):
        folder = os.path.join(tempfile.mkdtemp(), "specs")
        self.addCleanup(__import__("shutil").rmtree, os.path.dirname(folder), True)
        bare = os.path.join(tempfile.mkdtemp(), "remote.git")
        self.addCleanup(__import__("shutil").rmtree, os.path.dirname(bare), True)
        self.git("init", "-q", "--bare", bare, repo=os.path.dirname(bare))
        code, out, err = self.paths("set", "--specs", folder, "--init")
        self.assertEqual(code, 0, err)
        self.assertNotIn("cannot do", err)
        who = {"GIT_AUTHOR_NAME": "Loop Test", "GIT_AUTHOR_EMAIL": "loop@example.invalid",  # a runner has no git identity
               "GIT_COMMITTER_NAME": "Loop Test", "GIT_COMMITTER_EMAIL": "loop@example.invalid"}
        patch = mock.patch.dict(os.environ, who)  # (the guard refuses a config written into the specs repo meanwhile)
        patch.start()
        self.addCleanup(patch.stop)
        code, out, err = self.paths("identity", env=who)
        self.assertEqual(code, 0, out + err)
        write(folder, "engineering-loop.md", "settings\n")
        self.assertEqual(loop_paths.run_in(folder, ["add", "-A"], capture_output=True, check=False).returncode, 0)
        done = loop_paths.run_in(folder, ["commit", "-q", "-m", "settings"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(loop_paths.run_in(folder, ["remote", "add", "origin", bare], capture_output=True,
                                           check=False).returncode, 0)
        loop_paths.ANCHORS.clear()  # the loop's own `remote add` rewrote the config: a new step takes a new anchor
        allow_remote(bare, home=self.home)  # the loop's git allows no file transport but for a listed local remote
        pushed = loop_paths.run_in(folder, ["push", "origin", "HEAD"], capture_output=True, text=True, check=False)
        self.assertEqual(pushed.returncode, 0, pushed.stderr)


if __name__ == "__main__":
    unittest.main()
