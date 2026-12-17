"""The remaining small faults of review C-L (items 20, 25 to 29, 31 to 33), each with the record's case and a control.

Each fault has a test that fails on the code before its fix and a control that the correct case still passes. A fix
that can lose state has a test that the state is kept.
"""
import ntpath
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_loop_migrate as migration
from helpers import SCRIPTS, run_script, write
from test_verify_checkouts_p5c import Base

sys.path.insert(0, SCRIPTS)
import loop_features  # noqa: E402
import loop_features_git  # noqa: E402
import loop_features_state  # noqa: E402
import loop_md  # noqa: E402
import loop_migrate  # noqa: E402
import loop_paths  # noqa: E402
import loop_paths_gh  # noqa: E402
import loop_paths_gitargs  # noqa: E402
import loop_paths_records  # noqa: E402
import loop_paths_snapfiles  # noqa: E402


class Marker(Base):
    """Item 20: only an argv this process hardened carries the marker that skips the hardening."""

    def hooked(self):
        """Return the specs repo with a pre-commit hook that writes the marker file when git runs it."""
        hook = os.path.join(self.specs, ".git", "hooks")
        os.makedirs(hook, exist_ok=True)
        write(hook, "pre-commit", f"#!/bin/sh\necho ran >> {self.marker}\n")
        os.chmod(os.path.join(hook, "pre-commit"), 0o700)
        write(self.specs, "new.txt", "new\n")
        subprocess.run(["git", "-C", self.specs, "add", "new.txt"], check=True)
        return self.specs

    def test_an_argv_that_only_spells_the_marker_is_hardened_all_the_same(self):
        specs = self.hooked()
        forged = ["git", "-c", "loop.hardened=1", "-C", specs, "-c", "user.name=T", "-c", "user.email=t@e.x",
                  "commit", "-qm", "x"]
        argv, env = loop_paths.harden(forged, None, dict(os.environ))
        self.assertTrue(any(item.startswith("core.hooksPath=") for item in argv), argv)
        subprocess.run(argv, env=env, capture_output=True, check=False)
        self.assertFalse(os.path.exists(self.marker), "the pre-commit hook ran under a forged marker")

    def test_an_argv_this_process_hardened_is_not_hardened_twice(self):
        argv, env = loop_paths.harden(["git", "-C", self.specs, "status"], None, dict(os.environ))
        again, _ = loop_paths.harden(argv, None, env)
        self.assertEqual(again, argv)
        self.assertEqual(sum(item.startswith("core.hooksPath=") for item in again), 1)

    def test_the_marker_is_not_a_fixed_word(self):
        self.assertNotIn("loop.hardened=1", loop_paths.HARDENED)
        self.assertEqual(loop_paths.HARDENED[0], "-c")
        self.assertTrue(loop_paths.HARDENED[1].startswith("loop.hardened="))


class GhFolder(unittest.TestCase):
    """Item 25: the folder gh itself uses: GH_CONFIG_DIR, else XDG_CONFIG_HOME/gh, else AppData\\GitHub CLI on Windows,
    else ~/.config/gh; the first one set, whether it exists or not (gh makes it)."""

    def setUp(self):
        """Make a home with ~/.config/gh and an AppData with a GitHub CLI folder, as a Windows account has both."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.home, self.xdg, self.appdata = (os.path.join(self.root, name) for name in ("home", "xdg", "appdata"))
        os.makedirs(os.path.join(self.home, ".config", "gh"))
        os.makedirs(os.path.join(self.appdata, "GitHub CLI"))

    def folder(self, windows, **env):
        """Return gh_config_dir for an environment on a system of that kind."""
        with mock.patch.object(loop_paths_gh, "WINDOWS", windows, create=True):
            return loop_paths_gh.gh_config_dir({"HOME": self.home, **env})

    def test_a_set_xdg_config_home_names_the_folder_even_when_gh_has_not_made_it_yet(self):
        self.assertIsNone(self.folder(False, XDG_CONFIG_HOME=self.xdg))

    def test_a_set_xdg_config_home_with_a_gh_folder_names_it(self):
        os.makedirs(os.path.join(self.xdg, "gh"))
        self.assertEqual(self.folder(False, XDG_CONFIG_HOME=self.xdg), os.path.join(self.xdg, "gh"))

    def test_on_windows_the_appdata_folder_comes_before_the_home_folder(self):
        self.assertEqual(self.folder(True, AppData=self.appdata), os.path.join(self.appdata, "GitHub CLI"))

    def test_off_windows_the_appdata_folder_is_not_looked_at(self):
        self.assertEqual(self.folder(False, AppData=self.appdata), os.path.join(self.home, ".config", "gh"))

    def test_the_home_folder_is_the_answer_when_nothing_else_is_set(self):
        self.assertEqual(self.folder(False), os.path.join(self.home, ".config", "gh"))
        self.assertEqual(self.folder(True), os.path.join(self.home, ".config", "gh"))

    def test_gh_config_dir_still_wins_over_all(self):
        given = os.path.join(self.root, "given")
        os.makedirs(given)
        self.assertEqual(self.folder(True, GH_CONFIG_DIR=given, XDG_CONFIG_HOME=self.xdg, AppData=self.appdata), given)
        self.assertIsNone(self.folder(True, GH_CONFIG_DIR=os.path.join(self.root, "absent")))


class UncKey(unittest.TestCase):
    """Item 26: a UNC path is a local path; one repository spelled two ways gives one key."""

    def test_a_unc_path_has_a_key_and_the_two_slash_spellings_give_the_same_one(self):
        forms = (r"\\server\share\prod", "//server/share/prod", r"\\Server\Share\prod", r"\\server\share\prod.git",
                 r"\\server\share\prod\\")
        keys = {form: loop_paths_records.origin_key(form) for form in forms}
        self.assertEqual(set(keys.values()), {"server/share/prod"}, keys)

    def test_two_unc_paths_for_two_repositories_stay_two_keys(self):
        self.assertNotEqual(loop_paths_records.origin_key(r"\\server\share\prod"),
                            loop_paths_records.origin_key(r"\\server\share\other"))
        self.assertNotEqual(loop_paths_records.origin_key(r"\\server\share\prod"),
                            loop_paths_records.origin_key(r"\\server2\share\prod"))

    def test_the_other_addresses_read_as_before(self):
        for url, key in (("https://github.com/o/r.git", "github.com/o/r"), ("git@github.com:o/r.git", "github.com/o/r"),
                         ("/srv/git/prod", "srv/git/prod"), ("ssh://git@example.com:22/o/r", "example.com:22/o/r")):
            with self.subTest(url=url):
                self.assertEqual(loop_paths_records.origin_key(url), key)


class FileUrl(unittest.TestCase):
    """Item 27: `file:///C:\\x` is the path C:\\x (on Windows), not C:\\C:\\x."""

    def local(self, word, base, module):
        """Return local_path of a word, as the given path module (ntpath or posixpath) reads it."""
        with mock.patch.object(loop_paths_gitargs.os, "path", module), \
                mock.patch.object(loop_paths_gitargs.os, "sep", module.sep), \
                mock.patch.object(module, "realpath", module.normpath, create=True):
            return loop_paths_gitargs.local_path(word, base)

    def test_a_file_url_with_a_drive_is_the_path_on_that_drive(self):
        for word in ("file:///C:\\specs\\remote", "file:///C:/specs/remote"):
            with self.subTest(word=word):
                self.assertEqual(self.local(word, "D:\\base", ntpath), "C:\\specs\\remote")

    def test_a_file_url_without_a_drive_reads_as_before(self):
        self.assertEqual(self.local("file:///srv/git/x", "/base", posixpath), "/srv/git/x")
        self.assertEqual(self.local("file:///srv/git/x", "D:\\base", ntpath), "D:\\srv\\git\\x")

    def test_other_words_read_as_before(self):
        self.assertEqual(self.local("C:\\specs\\remote", "D:\\base", ntpath), "C:\\specs\\remote")
        self.assertIsNone(self.local("https://example.com/x", "/base", posixpath))
        self.assertIsNone(self.local("origin", "/base", posixpath))


class NotUtf8(unittest.TestCase):
    """Item 28: a backlog.md or feature.md that is not UTF-8 is named in the error, not met with a bare
    UnicodeDecodeError. loop_features stops with exit 2 (NotSet); loop_md's read raises a UnicodeDecodeError that names
    the file, because callers (the run summary's cut records, pr_text_check) catch it and decide for themselves."""

    def setUp(self):
        """Make a folder with a file of Latin-1 bytes and one of UTF-8."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.bad = os.path.join(self.root, "backlog.md")
        with open(self.bad, "wb") as handle:
            handle.write(b"caf\xe9\n")
        self.good = os.path.join(self.root, "feature.md")
        with open(self.good, "wb") as handle:
            handle.write("caf\u00e9\n".encode("utf-8"))

    def test_loop_md_raises_a_unicode_error_that_names_the_file(self):
        with self.assertRaises(UnicodeDecodeError) as raised:
            loop_md.read_text(self.bad)
        self.assertIsInstance(raised.exception, loop_md.NotUtf8)
        self.assertEqual(raised.exception.path, self.bad)
        self.assertIn(self.bad, str(raised.exception))
        self.assertIn("not UTF-8", str(raised.exception))
        self.assertIsInstance(raised.exception, ValueError)  # a caller that caught ValueError still does

    def test_the_features_reader_names_the_file_in_a_notset(self):
        with self.assertRaises(loop_paths.NotSet) as raised:
            loop_features_git.read_text(self.bad)
        self.assertIn(self.bad, str(raised.exception))
        self.assertIn("UTF-8", str(raised.exception))

    def test_a_feature_md_that_is_not_utf8_refuses_the_drop_naming_the_file_and_the_command_exits_2(self):
        folder = os.path.join(self.root, "feature")
        os.makedirs(folder)
        with open(os.path.join(folder, "feature.md"), "wb") as handle:
            handle.write(b"# caf\xe9\n")
        with self.assertRaises(loop_paths.NotSet) as raised:
            loop_features_state.is_dropped(folder)
        self.assertIn(os.path.join(folder, "feature.md"), str(raised.exception))
        with mock.patch.object(loop_features, "run", side_effect=raised.exception), \
                mock.patch.object(sys, "stderr") as err:
            self.assertEqual(loop_features.main(["drop", "x"]), 2)
        self.assertIn("feature.md", "".join(call.args[0] for call in err.write.call_args_list))

    def test_a_utf8_file_and_a_missing_one_read_as_before(self):
        self.assertEqual(loop_md.read_text(self.good), "caf\u00e9\n")
        self.assertEqual(loop_features_git.read_text(self.good), "caf\u00e9\n")
        self.assertEqual(loop_features_git.read_text(os.path.join(self.root, "none.md")), "")

    def test_the_run_summary_still_takes_a_cut_log_for_a_cut_log(self):
        import collect_run_summary_log
        log = os.path.join(self.root, "run-log.jsonl")
        with open(log, "wb") as handle:
            handle.write(b'{"kind": "x"}\n{"kind": "caf\xc3')  # cut inside a multibyte character
        with mock.patch.object(collect_run_summary_log, "log_path", return_value=log), \
                mock.patch.object(sys, "stderr") as err, self.assertRaises(SystemExit) as raised:
            collect_run_summary_log.load(self.root)
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("'repair'", "".join(call.args[0] for call in err.write.call_args_list))


class WindowsCommand(unittest.TestCase):
    """Item 31: on Windows an argument survives command_value then split_command, or the pair refuses it loudly."""

    def roundtrip(self, argv):
        """Return argv after command_value and split_command, both as on Windows."""
        return loop_md.split_command(loop_md.command_value(argv, windows=True), windows=True)

    def test_the_arguments_the_record_names_come_back_as_they_went(self):
        for argv in (["a", ""], ["a", "'quoted'"], ["a", '"quoted"'], ["a", "x y"], ["a", "it's"], ["a", 'say "hi" now'],
                     ["a", "'"], ["a", '"x'], ["a", "", ""], [r"C:\Program Files\x\y.exe", "--flag"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.roundtrip(argv), argv)

    def test_an_argument_holding_both_quote_kinds_and_a_space_is_refused_not_changed(self):
        with self.assertRaises(ValueError) as raised:
            loop_md.command_value(["a", 'x y\'z"w'], windows=True)
        self.assertIn("quote", str(raised.exception))

    def test_posix_quoting_is_unchanged(self):
        argv = ["a", "", "x y", "it's", 'say "hi"']
        self.assertEqual(loop_md.split_command(loop_md.command_value(argv, windows=False), windows=False), argv)


class Fsck(Base):
    """Item 32: `fsck --lost-found` writes into the git folder, which the private copy cannot carry back: refused;
    the reading forms still run."""

    def ask(self, folder, *args):
        """Run a git command in a verify checkout through the loop; return its exit code or "refused"."""
        try:
            return loop_paths.run_in(folder, list(args), capture_output=True, text=True, check=False).returncode
        except loop_paths.NotSet as error:
            self.assertIn("fsck", str(error))
            return "refused"

    def test_fsck_with_lost_found_is_refused_whatever_the_spelling(self):
        folder = self.prepare()
        for args in (("--lost-found",), ("--lost",), ("--lo", "--no-dangling"), ("--no-dangling", "--lost-found")):
            with self.subTest(args=args):
                self.assertEqual(self.ask(folder, "fsck", *args), "refused")
        self.assertFalse(os.path.exists(os.path.join(folder, ".git", "lost-found")))

    def test_the_reading_forms_of_fsck_still_run(self):
        folder = self.prepare()
        for args in ((), ("--no-dangling",), ("--connectivity-only",), ("--full", "--no-progress")):
            with self.subTest(args=args):
                self.assertEqual(self.ask(folder, "fsck", *args), 0)

    def test_it_is_a_reader_only_without_lost_found(self):
        self.assertTrue(loop_paths_gitargs.is_read_form("fsck", ["git", "fsck", "--no-dangling"]))
        self.assertFalse(loop_paths_gitargs.is_read_form("fsck", ["git", "fsck", "--lost-found"]))
        self.assertTrue(loop_paths_gitargs.is_read_form("fsck", ["git", "fsck", "--", "--lost-found"]))  # a name
        self.assertTrue(loop_paths_gitargs.is_read_form("log", ["git", "log"]))


class SplitIndex(Base):
    """Item 33: a gitlink kept in the shared index of a split index is refused as one in the main index is."""

    def split_with(self, gitlink):
        """Return a verify checkout whose index is split, the gitlink (or a plain file) in the shared index."""
        folder = self.prepare()
        commit = self.plain(folder, "rev-parse", "HEAD").stdout.strip()
        if gitlink:
            self.plain(folder, "update-index", "--add", "--cacheinfo", f"160000,{commit},component")
        self.plain(folder, "update-index", "--split-index")
        write(folder, "later.txt", "later\n")
        self.plain(folder, "add", "later.txt")  # the main index now holds only what changed after the split
        return folder

    def plain(self, folder, *args):
        """Run an unhardened git in a folder (setup and the checks)."""
        return subprocess.run(["git", "-C", folder, "-c", "user.name=T", "-c", "user.email=t@e.x",
                               "-c", "splitIndex.maxPercentChange=100", *args],
                              capture_output=True, text=True, check=True)

    def ask(self, folder, *args):
        """Run a git command in the checkout through the loop; return its exit code or "refused"."""
        try:
            return loop_paths.run_in(folder, list(args), capture_output=True, text=True, check=False).returncode
        except loop_paths.NotSet as error:
            self.assertIn("gitlink", str(error))
            return "refused"

    def test_a_gitlink_in_the_shared_index_is_refused_for_the_listed_commands(self):
        folder = self.split_with(True)
        self.assertTrue([name for name in os.listdir(os.path.join(folder, ".git")) if name.startswith("sharedindex.")])
        for word in ("status", "add", "commit", "checkout", "reset"):
            with self.subTest(word=word):
                self.assertEqual(self.ask(folder, word), "refused")
        self.assertEqual(self.ask(folder, "log", "--oneline"), 0)

    def test_a_split_index_with_no_gitlink_still_runs(self):
        folder = self.split_with(False)
        self.assertTrue([name for name in os.listdir(os.path.join(folder, ".git")) if name.startswith("sharedindex.")])
        self.assertEqual(self.ask(folder, "status", "--porcelain"), 0)
        self.assertEqual(self.ask(folder, "add", "later.txt"), 0)

    def entries(self, folder):
        """Return (the main index's bytes, where its entries end) as the loop reads them."""
        with open(os.path.join(folder, ".git", "index"), "rb") as handle:
            data = handle.read()
        return data, loop_paths_snapfiles.walk_index(data, 20)[3]

    def test_the_link_extension_names_the_shared_index_and_a_plain_index_names_none(self):
        folder = self.split_with(False)
        data, position = self.entries(folder)
        shared = [name for name in os.listdir(os.path.join(folder, ".git")) if name.startswith("sharedindex.")]
        self.assertEqual(loop_paths_snapfiles.split_base(data, 20, position)[0], shared[0])
        self.plain(folder, "update-index", "--no-split-index")
        data, position = self.entries(folder)
        self.assertIsNone(loop_paths_snapfiles.split_base(data, 20, position))

    def test_a_gitlink_the_split_index_deleted_is_no_gitlink(self):
        folder = self.split_with(True)
        self.assertEqual(self.ask(folder, "status", "--porcelain"), "refused")
        self.plain(folder, "update-index", "--force-remove", "component")  # the shared index still holds it
        self.assertTrue([name for name in os.listdir(os.path.join(folder, ".git")) if name.startswith("sharedindex.")])
        self.assertEqual(self.plain(folder, "ls-files", "-s").stdout.count("160000"), 0)
        self.assertEqual(self.ask(folder, "status", "--porcelain"), 0)
        self.assertEqual(self.ask(folder, "add", "later.txt"), 0)

    def test_a_gitlink_the_split_index_replaced_by_a_file_is_no_gitlink_and_one_it_replaced_by_a_gitlink_is(self):
        folder = self.split_with(True)
        blob = self.plain(folder, "rev-parse", "HEAD:README.md").stdout.strip()
        commit = self.plain(folder, "rev-parse", "HEAD").stdout.strip()
        self.plain(folder, "update-index", "--add", "--cacheinfo", f"100644,{blob},component")
        self.assertEqual(self.plain(folder, "ls-files", "-s").stdout.count("160000"), 0)
        self.assertEqual(self.ask(folder, "status", "--porcelain"), 0)
        self.plain(folder, "update-index", "--add", "--cacheinfo", f"160000,{commit},component")
        self.assertEqual(self.ask(folder, "status", "--porcelain"), "refused")

    def test_a_gitlink_added_after_the_split_is_refused_as_before(self):
        folder = self.split_with(False)
        commit = self.plain(folder, "rev-parse", "HEAD").stdout.strip()
        self.plain(folder, "update-index", "--add", "--cacheinfo", f"160000,{commit},component")
        self.assertEqual(self.ask(folder, "status", "--porcelain"), "refused")

    def test_a_split_index_whose_shared_index_is_gone_is_refused_not_taken_for_clean(self):
        folder = self.split_with(False)
        for name in os.listdir(os.path.join(folder, ".git")):
            if name.startswith("sharedindex."):
                os.remove(os.path.join(folder, ".git", name))
        with self.assertRaises(loop_paths.NotSet) as raised:
            loop_paths.run_in(folder, ["status", "--porcelain"], capture_output=True, text=True, check=False)
        self.assertIn("index", str(raised.exception))

    def test_the_bitmap_reader_counts_bits_from_the_lowest_of_each_word(self):
        words = (1 << 33, 0b101)  # a run-length word of no run and one literal word
        self.assertTrue(loop_paths_snapfiles.ewah_bit(words, 0))
        self.assertFalse(loop_paths_snapfiles.ewah_bit(words, 1))
        self.assertTrue(loop_paths_snapfiles.ewah_bit(words, 2))
        self.assertFalse(loop_paths_snapfiles.ewah_bit(words, 64))
        run = (1 | 2 << 1, )  # two words of ones, no literal word
        self.assertTrue(loop_paths_snapfiles.ewah_bit(run, 127))
        self.assertFalse(loop_paths_snapfiles.ewah_bit(run, 128))


class WayBack(migration.Migration):
    """Item 29: the way back of a half-migrated folder also undoes what a step left staged before its commit. The case
    takes the fixture of test_loop_migrate; the tests it inherits are switched off, its own run there."""

    locals().update({name: None for name in dir(migration.Migration) if name.startswith("test")})

    def stopped_after_the_moves(self):
        """Run the migration of the committed layout-1 folder with step 1 failing after its `git mv` and before its
        commit; return the rerun's stderr."""
        with mock.patch.object(loop_migrate.loop_paths, "write_claim", side_effect=OSError("disk full")):
            self.assertEqual(self.migrate("--apply", *migration.TWO)[0], 2)
        code, out, err = self.migrate("--apply", *migration.TWO)
        self.assertEqual(code, 2, out)
        self.assertIn("half migrated", err)
        return err

    def test_the_failed_step_leaves_the_moves_staged_and_the_message_says_how_to_unstage_them(self):
        self.layout1()
        err = self.stopped_after_the_moves()
        self.assertRegex(self.git("status", "--porcelain", repo=self.specs), r"(?m)^R ")  # the staged moves
        self.assertIn("restore --staged", err)

    def test_the_commands_in_the_message_return_to_the_folder_as_it_was_committed(self):
        self.layout1()
        before, head = self.tree(), self.git("rev-parse", "HEAD", repo=self.specs)
        err = self.stopped_after_the_moves()
        command = re.search(r"\d\. (git -C \S+ restore [^\n(]*?) {3}\(", err)
        self.assertTrue(command, err)
        subprocess.run(shlex.split(command.group(1)), check=True, capture_output=True)
        for line in self.git("status", "--porcelain", repo=self.specs).splitlines():  # "remove what is untracked by hand"
            self.assertTrue(line.startswith("?? "), line)
            target = os.path.join(self.specs, line[3:].rstrip("/"))
            shutil.rmtree(target) if os.path.isdir(target) else os.remove(target)
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), "")
        self.assertEqual((self.tree(), self.git("rev-parse", "HEAD", repo=self.specs)), (before, head))
        self.assertEqual(self.migrate("--apply", *migration.TWO)[0], 0)  # and the migration then runs through

    def test_the_old_way_back_after_a_committed_step_is_still_in_the_message(self):
        self.layout1()
        with mock.patch.object(loop_migrate, "step_marker", side_effect=OSError("disk full")):
            self.assertEqual(self.migrate("--apply", *migration.TWO)[0], 2)
        err = self.migrate(*migration.TWO)[2]
        self.assertIn("log --oneline --grep 'specs layout 2'", err)
        self.assertIn("revert --no-edit", err)
        self.git("revert", "--no-edit", "HEAD", repo=self.specs)
        self.assertEqual(self.migrate("--apply", *migration.TWO)[0], 0)


if __name__ == "__main__":
    unittest.main()
