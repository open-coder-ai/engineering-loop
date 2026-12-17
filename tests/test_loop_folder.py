"""loop_folder, the folder mode's change set and facts (it had no tests of its own): a plain folder with snapshots."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_folder_scripts import Folder as Chosen

sys.path.insert(0, SCRIPTS)
import folder_backend  # noqa: E402
import loop_folder  # noqa: E402
import loop_paths  # noqa: E402


class Folder(Chosen):
    """A folder in folder mode whose snapshots are taken in process (folder_backend.do_snapshot), not through the
    `snapshot` command, which refuses a shell that an agent runs (the command is a person's step)."""

    def snapshot(self):
        """Take a snapshot of the folder; return the number it was given."""
        args = folder_backend.parser().parse_args(["--state", self.state, "snapshot", self.folder])
        with contextlib.redirect_stdout(io.StringIO()):
            folder_backend.do_snapshot(args)
        return len(folder_backend.chain(self.state))


class Mode(Folder):
    """in_git and mode: which folders are in folder mode."""

    def setUp(self):
        """Choose folder mode, and name the loop home in this process's environment."""
        super().setUp()
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, call, *args):
        """Return (exit code, error text) of a call that must stop."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            call(*args)
        return stop.exception.code, err.getvalue()

    def test_in_git_is_true_for_a_folder_holding_a_git_entry_and_for_every_folder_below_it(self):
        top = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(top, ".git"))
        deep = os.path.join(top, "a", "b")
        os.makedirs(deep)
        for folder in (top, deep):
            self.assertTrue(loop_folder.in_git(folder), folder)
        write(os.path.join(self.tmp, "linked"), ".git", "gitdir: x\n")  # a gitfile counts too
        self.assertTrue(loop_folder.in_git(os.path.join(self.tmp, "linked")))

    def test_in_git_is_false_for_a_folder_with_no_git_entry_anywhere_above_it(self):
        plain = os.path.join(self.tmp, "plain", "x")
        os.makedirs(plain)
        self.assertFalse(loop_folder.in_git(plain))

    def test_mode_names_the_real_folder_and_its_state_folder_for_the_chosen_folder(self):
        self.assertEqual(loop_folder.mode(self.folder), (os.path.realpath(self.folder), os.path.realpath(self.state)))

    def test_mode_follows_a_link_to_the_chosen_folder(self):
        link = os.path.join(self.tmp, "link")
        try:
            os.symlink(self.folder, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        self.assertEqual(loop_folder.mode(link), (os.path.realpath(self.folder), os.path.realpath(self.state)))

    def test_mode_is_none_for_a_folder_that_was_not_chosen(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        self.assertIsNone(loop_folder.mode(other))

    def test_mode_is_none_when_no_folder_was_ever_chosen(self):
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "empty-home")}):
            self.assertIsNone(loop_folder.mode(self.folder))

    def test_an_unreadable_record_stops_a_plain_folder_and_not_a_git_repo(self):
        write(os.path.join(self.tmp, "home"), loop_paths.FOLDER_MODE, "{not json")
        code, text = self.refused(loop_folder.mode, self.folder)
        self.assertEqual(code, 2)
        self.assertIn("cannot check", text)
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, ".git"))
        self.assertIsNone(loop_folder.mode(repo))


class Snapshots(Folder):
    """stored, live, changed and the diff, from snapshot 1 (src/rows.py) and later edits."""

    def setUp(self):
        """Choose folder mode, name the loop home, and make src/rows.py's later versions snapshot 2."""
        super().setUp()
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)

    def stop_of(self, call, *args):
        """Return the exit code of a call that must stop, its error text printed nowhere."""
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            call(*args)
        return stop.exception.code

    def test_the_empty_folder_is_snapshot_zero(self):
        self.assertEqual(loop_folder.stored(self.state, "0"), (0, {}, []))

    def test_a_stored_snapshot_is_found_by_its_number_and_by_latest(self):
        write(self.folder, "added.txt", "a\n")
        self.snapshot()
        number, files, unreadable = loop_folder.stored(self.state, "1")
        self.assertEqual((number, sorted(files), unreadable), (1, ["src/rows.py"], []))
        number, files, _ = loop_folder.stored(self.state, "latest")
        self.assertEqual((number, sorted(files)), (2, ["added.txt", "src/rows.py"]))

    def test_a_snapshot_that_does_not_exist_stops_with_exit_2(self):
        self.assertEqual(self.stop_of(loop_folder.stored, self.state, "9"), 2)

    def test_live_reads_the_folder_as_it_is_and_stores_nothing(self):
        write(self.folder, "now.txt", "n\n")
        log = os.path.join(self.state, "log.jsonl")
        with open(log, "rb") as handle:
            before = handle.read()
        files, unreadable = loop_folder.live(self.folder, self.state)
        self.assertEqual((sorted(files), unreadable), (["now.txt", "src/rows.py"], []))
        with open(log, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_changed_lists_what_was_added_removed_and_modified_since_a_snapshot(self):
        write(self.folder, "keep.txt", "k\n")
        write(self.folder, "gone.txt", "g\n")
        self.snapshot()
        write(self.folder, "src/rows.py", "rows = [1]\n")
        write(self.folder, "new.txt", "n\n")
        os.remove(os.path.join(self.folder, "gone.txt"))
        added, removed, modified, unreadable = loop_folder.changed(self.folder, "2", None)
        self.assertEqual((added, removed, modified, unreadable), (["new.txt"], ["gone.txt"], ["src/rows.py"], []))
        self.assertEqual(loop_folder.changed_files(self.folder, "2", None), ["gone.txt", "new.txt", "src/rows.py"])

    def test_nothing_changed_between_two_snapshots_of_an_untouched_folder(self):
        self.snapshot()
        self.assertEqual(loop_folder.changed(self.folder, "1", "2"), ([], [], [], []))
        self.assertEqual(loop_folder.diff_text(self.folder, "1", "2", []), "")
        self.assertEqual(loop_folder.numstat(self.folder, "1", "2"), [])

    def test_the_diff_of_a_modified_text_file_is_git_style_with_no_context(self):
        write(self.folder, "src/rows.py", "rows = [1]\nmore = 2\n")
        unread = []
        text = loop_folder.diff_text(self.folder, "1", None, unread)
        self.assertEqual(unread, [])
        self.assertEqual(text.splitlines()[:3], ["diff --git a/src/rows.py b/src/rows.py", "--- a/src/rows.py",
                                                "+++ b/src/rows.py"])
        self.assertIn("-rows = []", text.splitlines())
        self.assertIn("+rows = [1]", text.splitlines())
        self.assertIn("+more = 2", text.splitlines())
        self.assertTrue(text.endswith("\n"))

    def test_the_stored_copy_is_diffed_not_the_live_file_when_a_head_is_named(self):
        write(self.folder, "src/rows.py", "rows = [1]\n")
        self.snapshot()
        write(self.folder, "src/rows.py", "rows = [2]\n")  # edited after the snapshot
        self.assertIn("+rows = [1]", loop_folder.diff_text(self.folder, "1", "2", []).splitlines())

    def test_numstat_counts_added_and_removed_lines_per_text_file(self):
        write(self.folder, "src/rows.py", "rows = []\nb = 1\nc = 2\n")
        write(self.folder, "fresh.txt", "x\ny\n")
        self.assertEqual(sorted(loop_folder.numstat(self.folder, "1", None)), [(2, 0, "fresh.txt"), (2, 0, "src/rows.py")])

    def test_a_removed_file_is_all_removed_lines(self):
        os.remove(os.path.join(self.folder, "src", "rows.py"))
        self.assertEqual(loop_folder.numstat(self.folder, "1", None), [(0, 1, "src/rows.py")])

    def test_a_binary_file_has_no_numstat_and_is_unread_in_a_stored_diff(self):
        with open(os.path.join(self.folder, "pic.bin"), "wb") as handle:
            handle.write(b"\x00\x01\x02\xff" * 10)
        self.snapshot()
        self.assertEqual(loop_folder.numstat(self.folder, "1", "2"), [])
        unread = []
        self.assertEqual(loop_folder.diff_text(self.folder, "1", "2", unread), "")
        self.assertEqual(unread, [("pic.bin", loop_folder.BINARY)])

    def test_a_live_binary_file_is_left_to_the_caller_and_not_listed_as_unread(self):
        with open(os.path.join(self.folder, "pic.bin"), "wb") as handle:
            handle.write(b"\x00\x01\x02\xff" * 10)
        unread = []
        self.assertEqual(loop_folder.diff_text(self.folder, "1", None, unread), "")
        self.assertEqual(unread, [])

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_a_mode_change_alone_is_no_text_change(self):
        os.chmod(os.path.join(self.folder, "src", "rows.py"), 0o700)
        self.snapshot()
        self.assertEqual(list(loop_folder.diff_pairs(self.folder, "1", "2")), [])

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a file the process cannot read")
    def test_an_unreadable_file_is_changed_and_is_named_with_the_unread_note(self):
        secret = os.path.join(self.folder, "secret.txt")
        write(self.folder, "secret.txt", "s\n")
        os.chmod(secret, 0)
        self.addCleanup(os.chmod, secret, 0o600)
        unread = []
        loop_folder.diff_text(self.folder, "1", None, unread)
        self.assertIn(("secret.txt", loop_folder.UNREAD_NOTE), unread)
        self.assertIn("secret.txt", loop_folder.changed_files(self.folder, "1", None))

    def test_lines_of_splits_on_newline_only_and_drops_the_empty_last_line(self):
        for text, lines in (("a\nb\n", ["a", "b"]), ("a\nb", ["a", "b"]), ("", []), ("\n", [""]), ("a\n\n", ["a", ""]),
                            ("a\r\nb\r\n", ["a\r", "b\r"])):
            self.assertEqual(loop_folder.lines_of(text), lines, repr(text))

    def test_facts_name_the_folder_and_the_latest_snapshot_in_place_of_git(self):
        found = loop_folder.facts(self.folder)
        self.assertEqual((found["Production repo"], found["Branch"], found["Pushed"]),
                         (self.folder, "none (no git)", "n/a (no git)"))
        self.assertEqual(len(found["Head commit"]), 7)
        self.snapshot()
        self.assertNotEqual(loop_folder.facts(self.folder)["Head commit"], found["Head commit"])

    def test_facts_before_any_snapshot_say_none(self):
        fresh = tempfile.mkdtemp(prefix="el-fresh-")
        self.addCleanup(__import__("shutil").rmtree, fresh, True)
        with mock.patch.object(loop_folder, "mode", return_value=(self.folder, fresh)):
            self.assertEqual(loop_folder.facts(self.folder)["Head commit"], "none")


if __name__ == "__main__":
    unittest.main()
