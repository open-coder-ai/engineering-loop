"""Tests that import_spec_publish.py refuses what the importer refused and never writes over another writer's file."""
import json
import os
import unittest
from unittest import mock

from helpers import SYMLINKS, run_script, write
from import_spec_helpers import DOCUMENTS, EXPECTED, FEATURES, PLUGIN, SIX, Case, creating_call, read

import import_spec_publish  # noqa: E402
import import_spec_publish_text  # noqa: E402
import import_spec_publish_write  # noqa: E402
import loop_paths_win  # noqa: E402
from win_fakes import FakeKernel  # noqa: E402

MINE = "# a person's own brief, written while the import ran\n"


def tree(folder):
    """Return {relative name: text} of every file under a folder."""
    return {os.path.relpath(os.path.join(root, name), folder).replace(os.sep, "/"): read(root, name)
            for root, _, names in os.walk(folder) for name in names}


class RecordingKernel(loop_paths_win.Kernel):
    """The real Windows calls, noting what was opened and closed as the fake does."""

    def __init__(self):
        super().__init__()
        self.opened, self.closed, self.held = [], [], {}

    def create(self, path, access, share, disposition, flags):
        """Open as the real call does, and note it."""
        self.opened.append((path, access, share, disposition, flags))
        handle = super().create(path, access, share, disposition, flags)
        self.held[handle] = path
        return handle

    def close(self, handle):
        """Close, and note which path it was."""
        self.closed.append(self.held.get(handle))
        super().close(handle)


class Writes(Case):
    """What a publish writes."""

    def test_each_sample_is_written_as_the_importer_wrote_it_and_no_lock_is_left(self):
        for kind in ("speckit", "openspec", "bmad"):
            with self.subTest(kind):
                out = os.path.join(self.tmp, f"{kind}-out")
                code, _, error = self.publish(self.stage(kind), out)
                self.assertEqual(code, 0, error)
                self.assertEqual(tree(out), tree(os.path.join(EXPECTED, kind)))
                if os.name != "nt":  # Windows keeps no permission bits: its folders always read 0o777
                    self.assertEqual(oct(os.stat(out).st_mode & 0o777), "0o755")

    def test_the_six_files_are_written_to_an_existing_folder_and_nothing_else_is_touched(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        self.assertEqual(self.publish(self.stage(), out)[0], 0)
        self.assertEqual(sorted(os.listdir(out)), sorted([*SIX, "notes.txt"]))

    def test_an_imported_file_is_its_owners_alone_in_a_new_folder_and_in_one_that_is_there(self):
        held = os.path.join(self.tmp, "held")
        os.makedirs(held)
        for out in (os.path.join(self.tmp, "new"), held):
            with self.subTest(os.path.basename(out)):
                before = os.umask(0o022)
                try:
                    code, _, error = self.publish(self.stage(), out)
                finally:
                    os.umask(before)
                self.assertEqual(code, 0, error)
                if os.name != "nt":  # Windows keeps no permission bits
                    self.assertEqual({oct(os.stat(os.path.join(out, name)).st_mode & 0o777) for name in SIX}, {"0o600"})

    def test_staged_files_that_are_not_exactly_the_six_are_refused(self):
        for number, change in enumerate(("remove", "approval", "other")):
            with self.subTest(change):
                stage = self.stage()
                if change == "remove":
                    os.remove(os.path.join(stage, "rules.md"))
                else:
                    write(stage, "approval.json" if change == "approval" else "other.md", "# x\n")
                out = os.path.join(self.tmp, f"o{number}")
                code, _, error = self.publish(stage, out)
                self.assertEqual((code, "are not the six project files" in error), (2, True), error)
                self.assertFalse(os.path.exists(out))

    @SYMLINKS
    def test_a_link_in_the_staging_folder_or_the_destination_path_is_refused(self):
        stage = self.stage()
        os.symlink(os.path.join(stage, "brief.md"), os.path.join(stage, "link.md"))
        code, _, error = self.publish(stage, os.path.join(self.tmp, "a"))
        self.assertEqual((code, "is a symbolic link" in error), (2, True))
        real = os.path.join(self.tmp, "real")
        os.makedirs(real)
        os.symlink(real, os.path.join(self.tmp, "via"))
        code, _, error = self.publish(self.stage(), os.path.join(self.tmp, "via", "out"))
        self.assertEqual((code, "lies under a symbolic link" in error), (2, True))
        self.assertEqual(os.listdir(real), [])

    def test_a_staged_file_over_two_megabytes_or_not_utf8_is_refused(self):
        stage = self.stage()
        write(stage, "brief.md", "x" * 2_000_001)
        self.assertIn("is over 2000000 bytes", self.publish(stage, os.path.join(self.tmp, "a"))[2])
        with open(os.path.join(stage, "brief.md"), "wb") as handle:
            handle.write(b"\xff\xfe")
        self.assertIn("is not valid UTF-8", self.publish(stage, os.path.join(self.tmp, "a"))[2])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "a")))

    def test_an_empty_staged_file_is_refused_and_nothing_is_written(self):
        stage = self.stage()
        write(stage, "preflight.md", "\n")
        out = os.path.join(self.tmp, "a")
        code, _, error = self.publish(stage, out)
        self.assertEqual((code, "preflight.md in the staging folder is empty" in error), (2, True), error)
        self.assertFalse(os.path.exists(out))


class Place(Case):
    """Where a publish may write: inside the specs repo's work tree, never through a link, never over a file."""

    def test_a_destination_outside_any_git_work_tree_is_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as bare:
            out = os.path.join(os.path.realpath(bare), "proj")
            code, _, error = self.publish(self.stage(), out)
            self.assertEqual((code, "is not inside a git work tree" in error), (2, True), error)
            self.assertFalse(os.path.exists(out))

    def test_a_work_tree_whose_top_is_the_filesystem_root_is_refused(self):
        result = mock.Mock(returncode=0, stdout="/\n")
        with mock.patch.object(import_spec_publish.subprocess, "run", return_value=result), \
                self.assertRaises(SystemExit) as stopped, mock.patch("sys.stderr") as err:
            import_spec_publish.publish(self.stage(), os.path.join(self.tmp, "a"))
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("top of the specs repo", "".join(str(call) for call in err.write.call_args_list))

    def test_the_top_of_the_work_tree_itself_is_refused_as_a_destination(self):
        code, _, error = self.publish(self.stage(), self.tmp)
        self.assertEqual((code, "inside the specs repo" in error), (2, True), error)

    @SYMLINKS
    def test_a_linked_feature_folder_inside_a_split_cannot_carry_a_file_out_of_the_repo(self):
        import tempfile
        project = os.path.join(self.tmp, "proj")
        write(project, ".layout", "specs-layout: 2\n")
        write(project, "sp/split.md", "kind: project\n")
        stage = self.split_stage("sp")
        os.remove(os.path.join(stage, "split.md"))  # the split has its own
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        os.symlink(outside.name, os.path.join(project, "sp", FEATURES[1]))
        code, _, error = self.publish(stage, os.path.join(project, "sp"))
        self.assertEqual((code, "symbolic link" in error), (2, True), error)
        self.assertEqual(os.listdir(outside.name), [])
        self.assertEqual(sorted(os.listdir(os.path.join(project, "sp"))), [FEATURES[1], "split.md"])

    def test_a_git_work_tree_the_loop_does_not_know_as_a_specs_repo_is_refused(self):
        out = os.path.join(self.other_repo(), "proj")
        code, _, error = self.publish(self.stage(), out)
        self.assertEqual((code, "is not in a specs repo the loop knows" in error), (2, True), error)
        self.assertFalse(os.path.exists(out))

    def test_the_repo_the_publisher_was_started_from_is_never_the_specs_repo(self):
        product = self.other_repo()
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": product}):
            code, _, error = run_script("import_spec_publish.py", "publish", self.stage(), "--out",
                                        os.path.join(product, "proj"), cwd=product)
        self.assertEqual((code, "production repo" in error), (2, True), error)
        self.assertFalse(os.path.exists(os.path.join(product, "proj")))

    def test_a_repo_the_loop_records_as_a_production_repo_is_never_the_specs_repo(self):
        import tempfile
        product = self.other_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(home.name, "repos.json", json.dumps({"projects": {"k": {"specs": self.tmp, "name": "n", "root": product}}}))
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": product, "ENGINEERING_LOOP_HOME": home.name}):
            code, _, error = run_script("import_spec_publish.py", "publish", self.stage(), "--out",
                                        os.path.join(product, "proj"), cwd=self.cwd)
        self.assertEqual((code, "production repo" in error), (2, True), error)
        self.assertFalse(os.path.exists(os.path.join(product, "proj")))

    def test_a_destination_under_the_agents_own_config_folders_is_refused(self):
        for folder in (".claude", ".agents"):
            with self.subTest(folder):
                out = os.path.join(self.tmp, folder, "proj")
                code, _, error = self.publish(self.stage(), out)
                self.assertEqual((code, "agent configuration" in error), (2, True), error)
                self.assertFalse(os.path.exists(out))

    @SYMLINKS
    def test_a_folder_swapped_for_a_link_after_every_check_still_writes_nothing_outside(self):
        import tempfile
        project = os.path.join(self.tmp, "proj")
        write(project, ".layout", "specs-layout: 2\n")
        for feature in FEATURES:
            write(project, f"sp/{feature}/keep.txt", "mine\n")
        write(project, "sp/split.md", "kind: project\n")
        stage = self.split_stage("sp")
        os.remove(os.path.join(stage, "split.md"))
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        owner, call = creating_call()
        real, swapped, escaped = getattr(owner, call), [], []

        def swapping(*args, **kwargs):
            """Just before the first feature file is created, swap every feature folder for a link out of the repo.
            A held folder on Windows refuses the rename, which ends the import: either way nothing lands outside."""
            if "feature.md" in [os.path.basename(str(arg)) for arg in args[:2]] and not swapped:
                swapped.append(1)
                for feature in FEATURES:
                    folder = os.path.join(project, "sp", feature)
                    os.rename(folder, folder + ".moved")
                    os.symlink(outside.name, folder)
            done = real(*args, **kwargs)
            if os.listdir(outside.name):
                escaped.append(os.listdir(outside.name))  # the rollback would delete it again: look at once
            return done

        with mock.patch.object(owner, call, swapping), mock.patch("sys.stderr"):
            try:
                import_spec_publish.publish(stage, os.path.join(project, "sp"))
            except SystemExit:
                pass
        self.assertTrue(swapped)
        self.assertEqual(escaped, [])
        self.assertEqual(os.listdir(outside.name), [])

    def test_without_dir_fd_every_folder_is_held_so_none_can_be_renamed_while_a_file_is_made(self):
        """The Windows calls on fakes: each folder is opened with no FILE_SHARE_DELETE, and the files are written."""
        out = os.path.join(self.tmp, "held")
        os.makedirs(out)
        kernel = RecordingKernel() if os.name == "nt" else FakeKernel()  # the fakes are POSIX calls
        with mock.patch.object(import_spec_publish_write, "DIR_FD", False), \
                mock.patch.object(import_spec_publish_write.below, "IMPL", loop_paths_win.Windows(kernel)):
            import_spec_publish_write.write_into(out, {"sp/one/feature.md": b"kept\n"})
        self.assertEqual(read(out, "sp/one/feature.md"), "kept\n")
        folders = [(path, share) for path, _, share, _, flags in kernel.opened if flags & loop_paths_win.BACKUP_SEMANTICS]
        self.assertEqual({os.path.basename(path) for path, _ in folders}, {"held", "sp", "one"})
        self.assertEqual([path for path, share in folders if share & loop_paths_win.SHARE_DELETE], [])
        self.assertEqual({path for path, _ in folders} - set(kernel.closed), set())

    def test_the_out_folder_being_a_file_is_a_clean_refusal(self):
        out = write(self.tmp, "proj", "a file\n")
        code, _, error = self.publish(self.stage(), out)
        self.assertEqual((code, "Traceback" in error, "is not a folder" in error), (2, False, True), error)
        self.assertEqual(read(self.tmp, "proj"), "a file\n")

    @SYMLINKS
    def test_a_dangling_link_where_a_file_goes_is_a_clean_refusal_and_writes_nothing(self):
        out = os.path.join(self.tmp, "held")
        os.makedirs(out)
        os.symlink(os.path.join(self.tmp, "nowhere", "x.md"), os.path.join(out, "rules.md"))
        code, _, error = self.publish(self.stage(), out)
        self.assertEqual((code, "Traceback" in error, "already holds rules.md" in error), (2, False, True), error)
        self.assertEqual(sorted(os.listdir(out)), ["rules.md"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nowhere")))


class Cleaning(Case):
    """The checks the importer made on the text it wrote: now made on the text the skill staged."""

    def refused(self, stage, expect):
        """Publish a staged folder and assert that it is refused with a message holding expect, and nothing written."""
        out = os.path.join(self.tmp, "out" + str(self.count))
        code, _, error = self.publish(stage, out)
        self.assertEqual((code, expect in error, "Traceback" in error), (2, True, False), error)
        self.assertFalse(os.path.exists(out))

    def test_a_control_character_is_refused(self):
        for char in ("\x00", "\x07", "\x1b", "\x7f", "\x85", " ", "\r"):
            with self.subTest(char=repr(char)):
                stage = self.edit(self.stage(), "brief.md", "People get", f"People{char}get")
                self.refused(stage, "control character")

    def test_a_tab_and_a_newline_are_not_control_characters(self):
        stage = self.edit(self.stage(), "brief.md", "People get", "People\tget")
        self.assertEqual(self.publish(stage, os.path.join(self.tmp, "ok"))[0], 0)

    def test_a_comment_opener_that_is_not_the_templates_is_refused(self):
        stage = self.edit(self.stage("speckit"), "brief.md", "Keep one list: ", "Keep a | list <!-- x --> ")
        self.refused(stage, "comment")
        stage = self.edit(self.stage(), "brief.md", "- Different hours", "- <!-- Different hours")
        self.refused(stage, "comment")

    def test_an_arrow_in_a_cell_is_text_when_no_comment_is_open_and_a_comment_still_is_not(self):
        """C-O-7: `-->` outside a comment closes nothing; one next to an opener is refused as before."""
        stage = self.edit(self.stage("speckit"), "brief.md", "Keep one list:", "Cart --> checkout in one click:")
        self.assertEqual(self.publish(stage, os.path.join(self.tmp, "arrow"))[0], 0)
        stage = self.edit(self.stage("speckit"), "brief.md", "Keep one list:", "Keep --> <!-- hid")
        self.refused(stage, "comment")

    def test_invisible_and_direction_characters_and_any_byte_order_mark_are_refused(self):
        chars = ("\u202a", "\u202e", "\u2066", "\u2069", "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff",
                 "\u200e", "\u200f", "\u061c", "\u00ad", "\u180e", "\u2061", "\u2064", "\ufe00", "\ufe0f",
                 "\u3164", "\U000e0001", "\U000e0041", "\U000e007f")
        for char in chars:
            with self.subTest(char=repr(char)):
                stage = self.edit(self.stage(), "brief.md", "People get", f"People{char}get")
                self.refused(stage, "control character")
        stage = self.stage()
        write(stage, "brief.md", "\ufeff" + read(stage, "brief.md"))
        self.refused(stage, "control character")

    def test_the_comments_allowed_are_the_exact_whole_line_comments_of_the_files_own_templates(self):
        forged = {
            "brief.md": ("- Different hours for different alert types",
                         "<!-- Imported item: a --> <!-- HIDDEN --> b. Confirm the name: the loop runs by it. -->"),
            "rules.md": ("## Sensitive paths", "<!-- to fill in --> ## Sensitive paths"),
            "decisions.md": ("## Stack", "<!-- Imported draft. An ID is G and digits only. -->\n## Stack"),
            "preflight.md": ("- Stop after: [3] items failed or parked in a row",
                             "- Stop after: [3] items failed or parked in a row <!-- to fill in -->"),
        }
        for name, (old, new) in forged.items():
            with self.subTest(name):
                self.refused(self.edit(self.stage(), name, old, new), "comment")

    def test_a_backslash_before_a_pipe_escapes_the_backslash_not_the_pipe(self):
        stage = self.edit(self.stage("speckit"), "brief.md", "Keep one list: A person", "Keep a \\\\| list: A person")
        self.refused(stage, "cells")

    def test_a_tilde_fence_hides_table_rows_and_a_backtick_fence_inside_it_does_not_close_it(self):
        stage = self.stage()
        write(stage, "brief.md", read(stage, "brief.md") + "\n~~~\n| a | b |\n| c |\n```\n| d |\n~~~\n")
        self.assertEqual(self.publish(stage, os.path.join(self.tmp, "ok"))[0], 0)
        stage = self.stage()
        write(stage, "brief.md", read(stage, "brief.md") + "\n~~~\n| a |\n~~~\n| a | b |\n| c |\n")
        self.refused(stage, "cells")

    def test_a_template_token_left_in_a_file_is_refused_in_every_file(self):
        for name in SIX:
            with self.subTest(name):
                stage = self.stage()
                write(stage, name, read(stage, name) + "\n__GOAL__\n")
                self.refused(stage, "template token")

    def test_a_pipe_that_changes_a_tables_cell_count_is_refused(self):
        stage = self.edit(self.stage("speckit"), "brief.md", "Keep one list: A person", "Keep a | list: A person")
        self.refused(stage, "cells")
        stage = self.edit(self.stage(), "decisions.md", "| Keep times in UTC |", "| Keep | times in UTC |")
        self.refused(stage, "cells")

    def test_an_escaped_pipe_and_a_pipe_in_text_outside_a_table_are_not_refused(self):
        stage = self.edit(self.stage("speckit"), "brief.md", "Keep one list: A person", "Keep a \\| list: A person")
        self.assertEqual(self.publish(stage, os.path.join(self.tmp, "ok"))[0], 0)
        stage = self.edit(self.stage(), "brief.md", "- Different hours", "- Hours a | b")
        self.assertEqual(self.publish(stage, os.path.join(self.tmp, "ok2"))[0], 0)

    def test_the_findings_the_to_fill_in_markers_cause_are_not_refused(self):
        for kind in ("speckit", "openspec", "bmad"):
            with self.subTest(kind):
                self.assertEqual(self.publish(self.stage(kind), os.path.join(self.tmp, kind))[0], 0)


class Refusals(Case):
    """The publisher never writes an approval, never writes over one, and never writes over a draft."""

    def test_an_out_folder_that_holds_an_approval_is_refused_and_left_as_it_was(self):
        for place in ("approval.json", os.path.join("project", "approval.json")):
            with self.subTest(place):
                out = os.path.join(self.tmp, "approved-" + place.replace(os.sep, "-"))
                write(out, place, json.dumps({"approved_by": "a person"}))
                before = sorted(os.listdir(out))
                code, _, error = self.publish(self.stage(), out)
                self.assertEqual(code, 2)
                self.assertIn("already holds approval.json", error)
                self.assertEqual(sorted(os.listdir(out)), before)

    def test_an_out_folder_that_already_holds_a_project_file_is_refused_and_not_changed(self):
        out = os.path.join(self.tmp, "held")
        write(out, "brief.md", "# a person's own brief\n")
        code, _, error = self.publish(self.stage(), out)
        self.assertEqual(code, 2)
        self.assertIn("already holds brief.md", error)
        self.assertEqual(read(out, "brief.md"), "# a person's own brief\n")
        self.assertEqual(os.listdir(out), ["brief.md"])

    def test_a_file_written_into_an_existing_folder_during_the_import_is_kept(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        real = import_spec_publish.refuse_unsafe
        calls = []

        def racing(folder, names=()):
            """Pass the first check, then let another writer put a file in before the second (under the lock)."""
            real(folder, names)
            calls.append(1)
            if len(calls) == 1:
                write(out, "brief.md", MINE)

        with mock.patch.object(import_spec_publish, "refuse_unsafe", racing), self.assertRaises(SystemExit) as stopped, \
                mock.patch("sys.stderr"):
            import_spec_publish.publish(self.stage(), out)
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(read(out, "brief.md"), MINE)
        self.assertEqual(sorted(os.listdir(out)), ["brief.md", "notes.txt"])

    def test_a_file_another_writer_created_just_before_ours_is_not_removed_by_the_rollback(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        owner, call = creating_call()
        real, creates, first = getattr(owner, call), [], 0 if import_spec_publish_write.DIR_FD else 1

        def racing(*args, **kwargs):
            """Let another writer create the third file just before this import does."""
            path, flags = args[first:first + 2]
            if flags & os.O_EXCL and not str(path).endswith(".lock"):
                creates.append(path)
                if len(creates) == 3:
                    write(out, os.path.basename(str(path)), MINE)
            return real(*args, **kwargs)

        with mock.patch.object(owner, call, racing), self.assertRaises(SystemExit), \
                mock.patch("sys.stderr"):
            import_spec_publish.publish(self.stage(), out)
        theirs = os.path.basename(str(creates[2]))
        self.assertEqual(read(out, theirs), MINE)
        self.assertEqual(sorted(os.listdir(out)), sorted([theirs, "notes.txt"]))

    def test_a_folder_created_while_the_files_are_staged_is_kept_and_nothing_is_written(self):
        out = os.path.join(self.tmp, "new")
        real = import_spec_publish.tempfile.mkdtemp

        def mkdtemp(*args, **kwargs):
            """Stage, after another writer has created out with a file in it."""
            if kwargs.get("prefix") == ".import-spec-":
                write(out, "draft.md", MINE)
            return real(*args, **kwargs)

        with mock.patch.object(import_spec_publish.tempfile, "mkdtemp", mkdtemp), self.assertRaises(SystemExit) as stopped, \
                mock.patch("sys.stderr"):
            import_spec_publish.publish(self.stage(), out)
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(os.listdir(out), ["draft.md"])
        self.assertEqual([name for name in os.listdir(self.tmp) if name.startswith(".import-spec")], [])

    def test_the_lock_of_a_running_or_stopped_import_is_refused_and_named(self):
        out = os.path.join(self.tmp, "held")
        write(out, import_spec_publish.LOCK, "brief.md\n")
        with self.assertRaises(SystemExit) as stopped, mock.patch("sys.stderr") as err:
            import_spec_publish.publish(self.stage(), out)
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("stopped part way", "".join(str(call) for call in err.write.call_args_list))
        self.assertEqual(os.listdir(out), [import_spec_publish.LOCK])

    def test_a_stale_lock_names_only_the_files_its_import_wrote(self):
        out = os.path.join(self.tmp, "held")
        lock = os.path.join(out, import_spec_publish.LOCK)
        write(out, import_spec_publish.LOCK, "brief.md\nbacklog.md\n")
        write(out, "brief.md", "a half-written brief\n")
        message = import_spec_publish.stale_lock(out, lock)
        self.assertIn("check brief.md, which it may have written", message)
        self.assertNotIn("backlog.md", message.split("If none is running")[1])
        write(out, import_spec_publish.LOCK, "")
        os.remove(os.path.join(out, "brief.md"))
        self.assertIn("delete the lock: it wrote none of the six files", import_spec_publish.stale_lock(out, lock))


class Layout2(Case):
    """A layout-2 project folder in the scratch repo, and publishes into splits of it."""

    def setUp(self):
        super().setUp()
        self.project = os.path.join(self.tmp, "proj")
        write(self.project, ".layout", "specs-layout: 2\n")

    def into(self, split, stage=None):
        """Publish a staged split into a split of the project; return (exit code, stdout, stderr, split folder)."""
        out = os.path.join(self.project, split)
        code, text, error = self.publish(stage or self.split_stage(split), out)
        return code, text, error, out

    def test_a_split_gets_five_documents_a_split_file_and_a_folder_per_feature_as_the_importer_wrote_it(self):
        code, text, error, out = self.into("openspec-split")
        self.assertEqual(code, 0, text + error)
        self.assertEqual(tree(out), tree(os.path.join(EXPECTED, "openspec-split")))
        names = sorted(name for name in os.listdir(out) if os.path.isfile(os.path.join(out, name)))
        self.assertEqual(names, sorted(DOCUMENTS))
        self.assertFalse(os.path.exists(os.path.join(out, "approval.json")))

    def test_a_split_made_by_split_add_keeps_its_split_file(self):
        write(self.project, "release-1/split.md", "kind: project\n")
        stage = self.split_stage("release-1")
        os.remove(os.path.join(stage, "split.md"))
        code, text, error, out = self.into("release-1", stage)
        self.assertEqual(code, 0, text + error)
        self.assertEqual(read(out, "split.md"), "kind: project\n")

    def test_a_single_split_takes_no_project_documents(self):
        write(self.project, "solo/split.md", "kind: single\n")
        code, text, error, out = self.into("solo")
        self.assertEqual(code, 2, text + error)
        self.assertIn("is a single split", error)
        self.assertEqual(sorted(os.listdir(out)), ["split.md"])

    def test_a_split_that_holds_an_approval_or_a_document_is_refused_and_left_as_it_was(self):
        write(self.project, "release-1/split.md", "kind: project\n")
        write(self.project, "release-1/approval.json", "{}")
        stage = self.split_stage("release-1")
        os.remove(os.path.join(stage, "split.md"))
        code, text, error, out = self.into("release-1", stage)
        self.assertEqual((code, "never written over" in error), (2, True), text + error)
        os.remove(os.path.join(out, "approval.json"))
        write(out, "brief.md", "mine\n")
        code, text, error, _ = self.into("release-1", stage)
        self.assertEqual((code, "already holds brief.md" in error), (2, True), text + error)
        self.assertEqual(read(out, "brief.md"), "mine\n")
        self.assertEqual(sorted(os.listdir(out)), ["brief.md", "split.md"])

    def test_a_feature_name_another_split_holds_is_refused_and_nothing_is_written(self):
        write(self.project, "other/split.md", "kind: project\n")
        write(self.project, f"other/{FEATURES[1]}/feature.md", "# Feature: x\n")
        code, text, error, out = self.into("release-1")
        self.assertEqual(code, 2, text + error)
        self.assertIn(f"the feature name {FEATURES[1]} is already a feature of this project, in other", error)
        self.assertFalse(os.path.exists(out))

    def test_the_item_comment_of_a_feature_file_must_be_the_whole_line_with_one_opener(self):
        stage = self.split_stage()
        old = "<!-- Imported item: Settings. Confirm the name: the loop runs by it. -->"
        self.edit(stage, "settings/feature.md", old,
                  "<!-- Imported item: a --> <!-- HIDDEN --> b. Confirm the name: the loop runs by it. -->")
        code, _, error, out = self.into("openspec-split", stage)
        self.assertEqual((code, "comment" in error), (2, True), error)
        self.assertFalse(os.path.exists(out))

    def test_the_item_comment_of_a_feature_file_holds_a_short_plain_title_only(self):
        for title in ("x" * 201, "Settings <b>bold</b>", "Settings\u200bx"):
            with self.subTest(title=title[:20]):
                stage = self.split_stage()
                self.edit(stage, "settings/feature.md", "Imported item: Settings.", f"Imported item: {title}.")
                code, _, error, out = self.into("openspec-split", stage)
                self.assertEqual(code, 2, error)
                self.assertFalse(os.path.exists(out))

    def title_text(self, title):
        """Return the feature file of the staged split with this item title, as bytes."""
        stage = self.split_stage()
        self.edit(stage, "settings/feature.md", "Imported item: Settings.", f"Imported item: {title}.")
        return read(stage, "settings/feature.md").encode()

    def test_a_title_the_skill_allows_is_not_taken_for_a_comment(self):
        """C-O-7: `a < b` and the skill's own `< !--` and `-- >` escapes in an item title."""
        for title in ("a < b", "Cart < !-- x -- > y", "x > y", "a <3 b"):
            with self.subTest(title=title):
                import_spec_publish_text.check_text({"settings/feature.md": self.title_text(title)})

    def test_a_title_that_closes_or_opens_a_comment_is_still_refused(self):
        """C-O-7 control: a title that really would open, close or hide in a comment stays refused."""
        for title in ("a --> <!-- x", "a <!-- b", "a --!> b", "a --> b", "<b>x</b>", "a <!x"):
            with self.subTest(title=title), self.assertRaises(SystemExit):
                import_spec_publish_text.check_text({"settings/feature.md": self.title_text(title)})

    def test_a_split_whose_project_folder_has_no_layout_marker_is_refused(self):
        os.remove(os.path.join(self.project, ".layout"))
        write(self.project, "sp/split.md", "kind: project\n")
        stage = self.split_stage("sp")
        os.remove(os.path.join(stage, "split.md"))
        code, _, error, out = self.into("sp", stage)
        self.assertEqual((code, "layout 2" in error), (2, True), error)
        self.assertEqual(os.listdir(out), ["split.md"])

    def test_a_split_name_the_layout_keeps_is_refused(self):
        code, text, error, out = self.into("checks")
        self.assertEqual((code, "is not a split name" in error), (2, True), text + error)
        self.assertFalse(os.path.exists(out))

    def test_a_feature_name_that_is_not_valid_or_is_reserved_is_refused(self):
        for bad in ("UI", "ab", "design", "repair-1", "a_b"):
            with self.subTest(bad):
                stage = self.split_stage()
                os.rename(os.path.join(stage, FEATURES[0]), os.path.join(stage, bad))
                code, _, error, out = self.into("release-2", stage)
                self.assertEqual((code, "is not a feature name" in error), (2, True), error)
                self.assertFalse(os.path.exists(out))

    def test_staged_files_that_are_not_a_splits_are_refused(self):
        stage = self.split_stage()
        os.remove(os.path.join(stage, "rules.md"))
        code, _, error, out = self.into("release-3", stage)
        self.assertEqual((code, "are not a split's" in error), (2, True), error)
        stage = self.split_stage()
        write(stage, "split.md", "kind: single\n")
        self.assertEqual(self.into("release-3", stage)[0], 2)
        self.assertFalse(os.path.exists(out))


class Classification(unittest.TestCase):
    """The publisher is run by a person's session: no item session may run it, and no item skill names it."""

    def test_the_driver_adds_no_rule_for_it_whatever_path_an_item_session_writes(self):
        from test_headless_rules import allowed, session_rules
        rules = session_rules()
        for base in (f"{PLUGIN}/skills/run/../../scripts", f"{PLUGIN}/scripts"):
            for quote in ('"', ""):
                command = f"python {quote}{base}/import_spec_publish.py{quote} publish stage --out out"
                self.assertFalse(allowed(command, rules), command)

    def test_it_is_not_in_the_scripts_headless_json_lets_an_item_session_run(self):
        with open(os.path.join(PLUGIN, "scripts", "headless.json"), encoding="utf-8") as handle:
            self.assertNotIn("import_spec", json.dumps(json.load(handle)["claude"]["scripts"]))

    def test_the_idea_to_pr_skill_names_the_import_skill_and_leaves_review_to_the_person(self):
        with open(os.path.join(PLUGIN, "skills", "idea-to-pr", "references", "existing-documents.md"),
                  encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("import-spec", text)
        for name in ("Spec Kit", "OpenSpec", "BMAD"):
            self.assertIn(name, text)
        self.assertIn("never writes `approval.json`", text)

    def test_no_item_skill_names_it(self):
        for stage in ("run", "rules", "spec", "plan", "build", "verify", "ship"):
            for root, _, names in os.walk(os.path.join(PLUGIN, "skills", stage)):
                for name in names:
                    with open(os.path.join(root, name), encoding="utf-8") as handle:
                        self.assertNotIn("import_spec", handle.read(), os.path.join(root, name))


if __name__ == "__main__":
    unittest.main()
