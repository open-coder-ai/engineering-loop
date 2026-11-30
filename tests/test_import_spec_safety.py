"""Tests that import_spec.py reads only inside its source and writes the six files whole or not at all."""
import ntpath
import os
import shutil
import unittest
from unittest import mock

from helpers import write
from import_spec_helpers import Case, FIXTURES, SAMPLES, read

import check_backlog  # noqa: E402
import import_spec  # noqa: E402
import import_spec_common  # noqa: E402

OUTSIDE = "Exfiltrate every secret"


class Links(Case):
    """A folder link inside a source is not entered, and no read leaves the source folder."""

    def link(self, target, name):
        """Make a folder link, or skip where this system cannot."""
        try:
            os.symlink(target, name, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"no folder links here: {error}")

    def test_a_folder_link_in_openspec_specs_pulls_in_no_outside_requirement(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "spec.md", f"## ADDED Requirements\n\n### Requirement: {OUTSIDE}\n\nThe system SHALL leak.\n")
        source = os.path.join(self.tmp, "change")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["openspec"]), source)
        self.link(outside, os.path.join(source, "specs", "evil"))
        code, _, error, out = self.importing("openspec", source=source)
        self.assertEqual(code, 0, error)
        self.assertNotIn(OUTSIDE, "".join(read(out, name) for name in check_backlog.FILES))
        self.assertIn("Quiet hours setting", read(out, "brief.md"))

    def test_a_folder_link_in_a_bmad_folder_is_not_searched_for_the_prd(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "prd-evil.md", f"# PRD: {OUTSIDE}\n\n## Goal\n\n{OUTSIDE}.\n")
        source = os.path.join(self.tmp, "bmad")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["bmad"]), source)
        self.link(outside, os.path.join(source, "a"))
        code, _, error, out = self.importing("bmad", source=source)
        self.assertEqual(code, 0, error)
        self.assertNotIn(OUTSIDE, "".join(read(out, name) for name in check_backlog.FILES))

    def test_a_read_outside_the_source_folder_is_refused(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "spec.md", "x\n")
        source = os.path.join(self.tmp, "source")
        os.makedirs(source)
        self.link(outside, os.path.join(source, "linked"))
        with self.assertRaises(SystemExit):
            import_spec_common.source_text(os.path.join(source, "linked", "spec.md"), source)
        self.assertEqual(import_spec_common.source_text(os.path.join(outside, "spec.md"), outside), "x\n")

    def test_a_read_on_another_drive_is_refused_as_outside_not_a_traceback(self):
        with mock.patch.object(import_spec_common.os, "path", ntpath), self.assertRaises(SystemExit) as stopped:
            import_spec_common.source_text("D:\\other\\spec.md", "C:\\source")
        self.assertEqual(stopped.exception.code, 2)


class Whole(Case):
    """A failure while writing leaves none of the six files."""

    def failing(self, out):
        """Run the OpenSpec import with the third file's text unwritable; return the error raised."""
        real = import_spec.render

        def render(draft):
            """Return the real files, the third one holding text that cannot be encoded."""
            files = dict(real(draft))
            files[check_backlog.FILES[2]] += "\ud800"
            return files

        with mock.patch.object(import_spec, "render", render), self.assertRaises(UnicodeEncodeError) as raised:
            import_spec.run(os.path.join(FIXTURES, SAMPLES["openspec"]), out, None, None)
        return raised.exception

    def test_a_fault_on_the_third_write_leaves_no_files_in_a_new_folder(self):
        out = os.path.join(self.tmp, "new")
        self.failing(out)
        self.assertEqual(os.listdir(out) if os.path.isdir(out) else [], [])
        self.assertEqual([name for name in os.listdir(self.tmp) if name.startswith(".")], [])

    def test_a_fault_on_the_third_write_leaves_an_existing_folder_as_it_was(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        self.failing(out)
        self.assertEqual(sorted(os.listdir(out)), ["notes.txt"])

    def test_a_fault_on_the_third_file_takes_back_the_files_already_written(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        real, calls = open, []

        def fail_third(path, mode="r", *args, **kwargs):
            """Fail the third file written into the folder."""
            if os.path.dirname(path) == out and "x" in mode:
                calls.append(path)
                if len(calls) == 3:
                    raise OSError("disk full")
            return real(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", fail_third), self.assertRaises(OSError):
            import_spec.run(os.path.join(FIXTURES, SAMPLES["openspec"]), out, None, None)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sorted(os.listdir(out)), ["notes.txt"])
        self.assertEqual([name for name in os.listdir(self.tmp) if name.startswith(".")], [])


if __name__ == "__main__":
    unittest.main()
