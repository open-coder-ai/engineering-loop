"""import_spec.py never writes over a file another writer put in the out folder while the import ran."""
import os
import unittest
from unittest import mock

from helpers import write
from import_spec_helpers import Case, FIXTURES, SAMPLES, read

import check_backlog  # noqa: E402
import import_spec  # noqa: E402

MINE = "# a person's own brief, written while the import parsed\n"


class Publish(Case):
    """The six files are published without replacing anything, and a stopped import is reported, not built on."""

    def run_with_writer(self, out, name="brief.md"):
        """Run the OpenSpec import; while it renders, another writer puts a file in out. Return the exit raised."""
        real = import_spec.render

        def render(draft):
            """Render, after another writer has written into out."""
            write(out, name, MINE)
            return real(draft)

        with mock.patch.object(import_spec, "render", render), self.assertRaises(SystemExit) as stopped, \
                mock.patch("sys.stderr"):
            import_spec.run(os.path.join(FIXTURES, SAMPLES["openspec"]), out, None, None)
        return stopped.exception.code

    def test_a_file_written_into_an_existing_folder_during_the_import_is_kept(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        self.assertEqual(self.run_with_writer(out), 2)
        self.assertEqual(read(out, "brief.md"), MINE)
        self.assertEqual(sorted(os.listdir(out)), ["brief.md", "notes.txt"])

    def test_a_folder_created_while_the_files_are_staged_is_kept_and_nothing_is_written(self):
        out = os.path.join(self.tmp, "new")
        real = import_spec.tempfile.mkdtemp

        def mkdtemp(**kwargs):
            """Stage, after another writer has created out with a file in it."""
            write(out, "draft.md", MINE)
            return real(**kwargs)

        with mock.patch.object(import_spec.tempfile, "mkdtemp", mkdtemp), self.assertRaises(SystemExit) as stopped, \
                mock.patch("sys.stderr"):
            import_spec.run(os.path.join(FIXTURES, SAMPLES["openspec"]), out, None, None)
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(os.listdir(out), ["draft.md"])
        self.assertEqual([name for name in os.listdir(self.tmp) if name.startswith(".")], [])

    def test_the_lock_of_a_running_or_stopped_import_is_refused_and_named(self):
        out = os.path.join(self.tmp, "held")
        write(out, import_spec.LOCK, "brief.md\n")
        with self.assertRaises(SystemExit) as stopped, mock.patch("sys.stderr") as err:
            import_spec.run(os.path.join(FIXTURES, SAMPLES["openspec"]), out, None, None)
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("stopped part way", "".join(str(call) for call in err.write.call_args_list))
        self.assertEqual(os.listdir(out), [import_spec.LOCK])

    def test_a_stale_lock_names_only_the_files_its_import_wrote(self):
        out = os.path.join(self.tmp, "held")
        write(out, import_spec.LOCK, "brief.md\nbacklog.md\n")
        write(out, "brief.md", "a half-written brief\n")
        message = import_spec.stale_lock(out, os.path.join(out, import_spec.LOCK))
        self.assertIn("check brief.md, which it may have written", message)
        for name in check_backlog.FILES[1:]:
            self.assertNotIn(name, message.split("If none is running")[1])
        write(out, import_spec.LOCK, "")
        os.remove(os.path.join(out, "brief.md"))
        self.assertIn("delete the lock: it wrote none of the six files",
                      import_spec.stale_lock(out, os.path.join(out, import_spec.LOCK)))

    def test_an_import_into_an_existing_folder_writes_the_six_and_leaves_no_lock(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        with mock.patch("sys.stdout"):
            self.assertEqual(import_spec.run(os.path.join(FIXTURES, SAMPLES["openspec"]), out, None, None), 0)
        self.assertEqual(sorted(os.listdir(out)), sorted([*check_backlog.FILES, "notes.txt"]))


if __name__ == "__main__":
    unittest.main()
