"""C-G3 rows 13, 14, 18, 20, 23 to 26: Windows path forms, inline python writes into the plugin, a non-UTF-8 read,
brace ranges, a tag named like a project branch, and fetch's --refmap; each is read as the program reads it, and the
everyday correct form still passes."""
import os
import shlex
import sys
import tempfile
import unittest

from helpers import SCRIPTS
from test_gate_plugin_holes import OnItemBranch
from test_gate_project import ON_LOOP
from test_gate_project_wired import Wired

sys.path.insert(0, SCRIPTS)
import gate_base_files  # noqa: E402
import gate_folders  # noqa: E402
import gate_layout2  # noqa: E402
import gate_option_words  # noqa: E402
import gate_project  # noqa: E402
import gate_project_state  # noqa: E402
import gate_records  # noqa: E402

SEP = os.sep


class WindowsForms(unittest.TestCase):
    """Rows 13 and 14: a UNC path keeps its two leading separators and a drive's root stays the root."""

    def test_row_13_a_unc_path_to_a_ref_file_names_the_unc_repo_not_a_rooted_path(self):
        top, name = gate_records.ref_file("\\\\server\\share\\repo\\.git\\refs\\heads\\project\\x")
        self.assertEqual((top, name), (SEP * 2 + SEP.join(("server", "share", "repo")), ".git/refs/heads/project/x"))
        self.assertEqual(gate_records.ref_file("//server/share/repo/.git/HEAD")[0], top)
        self.assertEqual(gate_records.ref_file("\\\\?\\UNC\\server\\share\\repo\\.git\\HEAD")[0], top)
        self.assertEqual(gate_records.ref_file("\\\\?\\D:\\a\\repo\\.git\\HEAD")[0], SEP.join(("D:", "a", "repo")))
        found = gate_records.ref_file("\\\\.\\D:\\a\\repo\\.git\\refs\\heads\\x")
        self.assertEqual(found[0], SEP.join(("D:", "a", "repo")))

    def test_row_13_the_ordinary_forms_are_unchanged(self):
        self.assertEqual(gate_records.ref_file("/a/b/.git/refs/heads/x"), (SEP + SEP.join(("a", "b")),
                                                                         ".git/refs/heads/x"))
        self.assertEqual(gate_records.ref_file("D:\\r\\.git\\HEAD"), (SEP.join(("D:", "r")), ".git/HEAD"))
        self.assertIsNone(gate_records.ref_file("\\\\server\\share\\repo\\src\\a.py"))
        self.assertIsNone(gate_records.ref_file("/a/b/.git/config"))

    def test_row_14_a_drive_root_glob_starts_at_the_root_not_the_drives_current_folder(self):
        both = ("\\", "/")
        self.assertEqual(gate_layout2.folder_before("C:\\", both), "C:\\")
        self.assertEqual(gate_layout2.folder_before("C:/", both), "C:/")
        self.assertEqual(gate_layout2.folder_before("C:\\work\\", both), "C:\\work")
        self.assertEqual(gate_layout2.folder_before("C:\\work\\mine/big/d0", both), "C:\\work\\mine/big")
        self.assertEqual(gate_layout2.folder_before("/x/y"), "/x")
        self.assertEqual(gate_layout2.folder_before("/x"), os.sep)  # the root, spelled as the system spells it


class InlinePython(OnItemBranch):
    """Row 18: an inline python program that makes, removes or extracts into the plugin is refused."""

    def test_inline_python_that_writes_into_the_plugin_by_these_calls_is_refused(self):
        scripts = os.path.join(self.root, "scripts")
        for code in (f"import os; os.makedirs('{scripts}/x')", f"import os; os.mkdir('{scripts}/x')",
                     f"import os; os.rmdir('{scripts}/x')", f"import os; os.removedirs('{scripts}/x')",
                     f"import pathlib; pathlib.Path('{scripts}/x').touch()",
                     f"import tarfile; tarfile.open('a.tar').extractall('{scripts}')"):
            with self.subTest(code=code):
                self.assertTrue(self.refused(f"python3 -c {shlex.quote(code)}", self.outside), code)

    def test_inline_python_that_reads_the_plugin_or_writes_elsewhere_passes(self):
        scripts = os.path.join(self.root, "scripts")
        for code in (f"print(open('{scripts}/gate_trust.py').read())", f"import os; print(os.listdir('{scripts}'))",
                     f"import os; os.makedirs('{self.outside}/x')", f"import tarfile; tarfile.open('a.tar').extractall('x')"):
            with self.subTest(code=code):
                self.assertFalse(self.refused(f"python3 -c {shlex.quote(code)}", self.outside), code)


class SmallReads(unittest.TestCase):
    """Rows 20, 24 and 26: a binary file reads as none, a zero-padded range keeps its zeros, --refmap is a refspec."""

    def test_row_20_a_file_that_is_not_utf8_text_reads_as_none(self):
        with tempfile.TemporaryDirectory() as folder:
            binary, text = os.path.join(folder, "b.bin"), os.path.join(folder, "t.txt")
            with open(binary, "wb") as handle:
                handle.write(b"\xff\xfe\x00\x80")
            with open(text, "w", encoding="utf-8") as handle:
                handle.write("ok\n")
            self.assertIsNone(gate_base_files.read(binary))
            self.assertIsNone(gate_base_files.read(os.path.join(folder, "missing")))
            self.assertEqual(gate_base_files.read(text), "ok\n")

    def test_row_24_a_zero_padded_range_keeps_its_zeros_as_bash_writes_it(self):
        self.assertEqual(gate_folders.braces("{001..001}-export"), ["001-export"])
        self.assertEqual(gate_folders.braces("{001..003}"), ["001", "002", "003"])
        self.assertEqual(gate_folders.braces("{08..10}"), ["08", "09", "10"])
        self.assertEqual(gate_folders.braces("{1..3}"), ["1", "2", "3"])
        self.assertEqual(gate_folders.braces("{a..c}"), ["a", "b", "c"])

    def test_row_26_fetch_refmap_is_read_as_a_refspec_that_may_write_a_project_branch(self):
        def refused(command):
            return gate_project.git_refusals("fetch", shlex.split(command), ON_LOOP)
        self.assertTrue(refused("origin main --refmap=+refs/heads/*:refs/heads/project/*"))
        self.assertTrue(refused("--refmap=refs/heads/*:refs/heads/project/* origin main"))
        self.assertFalse(refused("origin main --refmap=refs/heads/*:refs/remotes/origin/*"))
        self.assertFalse(refused("origin main"))
        self.assertFalse(refused("origin"))


class TagBesideBranch(Wired):
    """Row 25: a tag named like a project branch does not change how its branch is listed."""

    def test_a_branch_listed_beside_a_tag_of_its_name_is_still_project_slash_name(self):
        self.git("tag", "project/alpha")
        self.assertIn("project/alpha", gate_project_state.state_of(self.repo).projects)
        self.assertEqual([each for each in gate_project_state.state_of(self.repo).projects if "heads/" in each], [])
        self.passes("git checkout project/alpha")


class OptionWords(unittest.TestCase):
    """gate_option_words: values read as the program reads them, whatever way the option is spelled."""

    def test_value_of_reads_a_separate_an_attached_a_bundled_and_an_abbreviated_long_value(self):
        read = gate_option_words.value_of
        for args in (["-t", "d"], ["-td"], ["-rt", "d"], ["-rtd"], ["--target-directory", "d"],
                     ["--target=d"], ["--tar", "d"], ["-S", "x", "-t", "d"], ["-Sx", "-td"]):
            self.assertEqual(read(args, "t", "target-directory", "S"), "d", args)
        for args in (["-r", "d"], ["--", "-t", "d"], ["-S", "t", "d"], ["--no-target-directory", "d"], []):
            self.assertIsNone(read(args, "t", "target-directory", "S"), args)

    def test_a_tar_target_in_old_style_comes_in_the_order_of_its_letters(self):
        old = gate_option_words.tar_old_style_value
        self.assertEqual(old(["xvCf", "dir", "a.tar"], "C"), "dir")
        self.assertEqual(old(["xvfC", "a.tar", "dir"], "C"), "dir")
        self.assertIsNone(old(["xvf", "a.tar"], "C"))
        self.assertIsNone(old(["-xvCf", "dir", "a.tar"], "C"))

    def test_operands_of_skips_the_value_of_an_option_that_takes_one(self):
        operands = gate_option_words.operands_of
        self.assertEqual(operands(["-b", "main", "x"], ("initial-branch",), "b"), ["x"])
        self.assertEqual(operands(["x", "--initial-branch", "main"], ("initial-branch",), "b"), ["x"])
        self.assertEqual(operands(["x", "--initial=main", "y"], ("initial-branch",), "b"), ["x", "y"])
        self.assertEqual(operands(["--", "-b", "x"], ("initial-branch",), "b"), ["-b", "x"])
