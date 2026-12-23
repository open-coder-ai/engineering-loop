"""Tests that import_spec_publish.py reads only inside a source and writes the staged files whole or not at all."""
import ntpath
import os
import shutil
import unittest
from unittest import mock

from helpers import SYMLINKS, run_script, write
from import_spec_helpers import Case, FIXTURES, SAMPLES, creating_call, read

import import_spec_publish  # noqa: E402

OUTSIDE = "Exfiltrate every secret"


class Links(Case):
    """A folder link inside a source is not entered, and no read leaves the source folder."""

    def listing(self, source, *extra):
        """Return (exit code, listed file names, stderr) of the source command."""
        code, out, error = run_script("import_spec_publish.py", "source", source, *extra)
        return code, [os.path.basename(line) for line in out.splitlines()], error

    def link(self, target, name):
        """Make a folder link, or skip where this system cannot."""
        try:
            os.symlink(target, name, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"no folder links here: {error}")

    def test_a_folder_link_in_openspec_specs_lists_no_outside_file(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "spec.md", f"## ADDED Requirements\n\n### Requirement: {OUTSIDE}\n\nThe system SHALL leak.\n")
        source = os.path.join(self.tmp, "change")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["openspec"]), source)
        self.link(outside, os.path.join(source, "specs", "evil"))
        code, names, error = self.listing(source)
        self.assertEqual(code, 0, error)
        self.assertEqual(names, ["design.md", "proposal.md", "spec.md", "tasks.md"])
        self.assertNotIn(os.path.join(source, "specs", "evil", "spec.md"), run_script(
            "import_spec_publish.py", "source", source)[1])

    def test_a_folder_link_in_a_bmad_folder_is_not_searched_for_the_prd(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "prd-evil.md", f"# PRD: {OUTSIDE}\n")
        source = os.path.join(self.tmp, "bmad")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["bmad"]), source)
        self.link(outside, os.path.join(source, "a"))
        code, names, error = self.listing(source)
        self.assertEqual((code, names), (0, ["arch-spine.md", "prd-plant-care.md"]), error)

    def test_a_read_outside_the_source_folder_is_refused(self):
        outside = os.path.join(self.tmp, "outside")
        write(outside, "spec.md", "x\n")
        source = os.path.join(self.tmp, "source")
        os.makedirs(source)
        self.link(outside, os.path.join(source, "linked"))
        with self.assertRaises(SystemExit):
            import_spec_publish.read_checked(os.path.join(source, "linked", "spec.md"), source)
        self.assertEqual(import_spec_publish.read_checked(os.path.join(outside, "spec.md"), outside), "x\n")

    def test_a_read_on_another_drive_is_refused_as_outside_not_a_traceback(self):
        with mock.patch.object(import_spec_publish.os, "path", ntpath), self.assertRaises(SystemExit) as stopped:
            import_spec_publish.read_checked("D:\\other\\spec.md", "C:\\source")
        self.assertEqual(stopped.exception.code, 2)

    @SYMLINKS
    def test_a_symbolic_link_for_a_spec_file_is_refused(self):
        source = os.path.join(self.tmp, "linked")
        os.makedirs(source)
        real = write(self.tmp, "real.md", read(os.path.join(FIXTURES, SAMPLES["speckit"]), "spec.md"))
        os.symlink(real, os.path.join(source, "spec.md"))
        code, _, error = run_script("import_spec_publish.py", "source", source)
        self.assertEqual(code, 2)
        self.assertIn("is a symbolic link", error)

    def test_a_source_file_that_is_not_utf8_is_one_error_line_naming_the_file_and_exit_2(self):
        source = os.path.join(self.tmp, "bad")
        os.makedirs(source)
        with open(os.path.join(source, "spec.md"), "wb") as handle:
            handle.write(b"# Plant care\n\n\xff\xfe caf\xe9\n")
        code, _, error = run_script("import_spec_publish.py", "source", source)
        self.assertEqual((code, error.count("\n"), "Traceback" in error), (2, 1, False))
        self.assertTrue(error.startswith("error: spec.md is not valid UTF-8"), error)

    def test_a_file_over_two_megabytes_is_refused_and_a_missing_source_too(self):
        source = write(self.tmp, "big/spec.md", "x" * 2_000_001)
        code, _, error = run_script("import_spec_publish.py", "source", os.path.dirname(source))
        self.assertEqual((code, "is over 2000000 bytes" in error), (2, True))
        self.assertEqual(run_script("import_spec_publish.py", "source", os.path.join(self.tmp, "nope"))[0], 2)

    def test_each_sample_lists_cleanly(self):
        for kind, path in SAMPLES.items():
            with self.subTest(kind):
                code, names, error = self.listing(os.path.join(FIXTURES, path))
                self.assertEqual(code, 0, error)
                self.assertTrue(names)


class Whole(Case):
    """A failure while writing leaves none of the staged files."""

    def leftovers(self):
        """Return the hidden names left in the scratch folder."""
        return [name for name in os.listdir(self.tmp) if name.startswith(".import-spec")]

    def test_a_fault_while_a_new_folder_is_staged_leaves_no_files_and_no_folder(self):
        out = os.path.join(self.tmp, "new")
        with mock.patch.object(import_spec_publish.os, "chmod", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            import_spec_publish.publish(self.stage(), out)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(self.leftovers(), [])

    def failing_creates(self, out, number, stage):
        """Publish with the number-th file created in out failing; return the paths it tried to create."""
        owner, call = creating_call()
        real, calls, first = getattr(owner, call), [], 0 if owner is import_spec_publish.os else 1

        def fail(*args, **kwargs):
            """Fail the file creation that is number-th in out."""
            path, flags = args[first:first + 2]
            if flags & os.O_EXCL and not str(path).endswith(".lock"):
                calls.append(path)
                if len(calls) == number:
                    raise OSError(28, "No space left on device", path)
            return real(*args, **kwargs)

        with mock.patch.object(owner, call, fail), self.assertRaises(SystemExit) as stopped:
            import_spec_publish.publish(stage, out)
        self.assertEqual(stopped.exception.code, 2)
        return calls

    def test_a_fault_on_the_third_file_takes_back_the_files_already_written(self):
        out = os.path.join(self.tmp, "held")
        write(out, "notes.txt", "mine\n")
        with mock.patch("sys.stderr"):
            calls = self.failing_creates(out, 3, self.stage())
        self.assertEqual(len(calls), 3)
        self.assertEqual(sorted(os.listdir(out)), ["notes.txt"])
        self.assertEqual(self.leftovers(), [])

    def test_a_fault_on_a_feature_file_removes_the_feature_folders_it_made(self):
        write(os.path.join(self.tmp, "proj"), ".layout", "specs-layout: 2\n")
        out = os.path.join(self.tmp, "proj", "release-1")
        write(out, "notes.txt", "mine\n")
        with mock.patch("sys.stderr"):
            self.failing_creates(out, 7, self.split_stage("release-1"))
        self.assertEqual(sorted(os.listdir(out)), ["notes.txt"])


if __name__ == "__main__":
    unittest.main()
