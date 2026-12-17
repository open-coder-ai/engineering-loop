"""The small faults of review C-L (items 18, 19, 21, 22, 23, 24, 30), each with the record's case and a control."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_verify_checkouts_p5c import Base

sys.path.insert(0, SCRIPTS)
import loop_md_text  # noqa: E402
import loop_paths  # noqa: E402
import loop_paths_files  # noqa: E402
import loop_paths_gitargs  # noqa: E402
import loop_paths_remotes  # noqa: E402
import loop_paths_layout  # noqa: E402

GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=T", "-c", "user.email=t@e.x"]


class Checkout(Base):
    """A verify checkout on the branch `work`, run through the loop's git."""

    def plain(self, folder, *args, text=True):
        """Run an unhardened git in a folder and return its output."""
        return subprocess.run([*GIT, "-C", folder, *args], capture_output=True, text=text, check=True).stdout

    def on_work(self):
        """Return a verify checkout switched from its detached HEAD to the branch `work`."""
        checkout = self.prepare()
        self.plain(checkout, "checkout", "-q", "-b", "work")
        return checkout

    def test_a_head_file_that_ends_in_crlf_is_read_as_git_reads_it(self):
        checkout = self.on_work()
        with open(os.path.join(checkout, ".git", "HEAD"), "wb") as handle:
            handle.write(b"ref: refs/heads/work\r\n")
        self.assertEqual(self.plain(checkout, "status", "--porcelain"), "")  # plain git takes it
        done = loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)

    def test_a_head_that_is_no_ref_the_loop_carries_is_still_refused(self):
        checkout = self.on_work()
        for text in (b"ref: refs/heads/wo\rrk\n", b"ref: refs/heads/work\r\r\n", b"ref: ../x\r\n"):
            with self.subTest(text=text):
                with open(os.path.join(checkout, ".git", "HEAD"), "wb") as handle:
                    handle.write(text)
                with self.assertRaises(loop_paths.NotSet):
                    loop_paths.run_in(checkout, ["status", "--porcelain"], capture_output=True, text=True, check=False)

    def test_the_attributes_of_info_attributes_apply_to_a_file_the_loop_adds(self):
        checkout = self.on_work()
        write(os.path.join(checkout, ".git"), "info/attributes", "*.txt text eol=lf\n")
        with open(os.path.join(checkout, "c.txt"), "wb") as handle:
            handle.write(b"x\r\ny\r\n")
        done = loop_paths.run_in(checkout, ["add", "c.txt"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        staged = subprocess.run([*GIT, "-C", checkout, "cat-file", "-p", ":c.txt"], capture_output=True, check=True)
        self.assertEqual(staged.stdout, b"x\ny\n")

    def test_a_file_added_with_no_attributes_is_staged_as_it_is(self):
        checkout = self.on_work()
        with open(os.path.join(checkout, "c.txt"), "wb") as handle:
            handle.write(b"x\r\ny\r\n")
        loop_paths.run_in(checkout, ["add", "c.txt"], capture_output=True, text=True, check=True)
        staged = subprocess.run([*GIT, "-C", checkout, "cat-file", "-p", ":c.txt"], capture_output=True, check=True)
        self.assertEqual(staged.stdout, b"x\r\ny\r\n")


class Files(unittest.TestCase):
    """The readers of a git folder's small files."""

    def test_a_gitfile_that_ends_in_crlf_names_the_same_path_as_one_that_ends_in_lf(self):
        for data in (b"gitdir: /x/y\r\n", b"gitdir: /x/y\n", b"gitdir: /x/y"):
            self.assertEqual(loop_paths_files.plain_path(data, "gitdir: ", "p", "t"), "/x/y", data)

    def test_a_gitfile_with_a_stray_carriage_return_or_a_second_line_is_still_refused(self):
        for data in (b"gitdir: /x/y\r\r\n", b"gitdir: /x/y\r", b"gitdir: /x/y\r\nmore\n", b"gitdir: /x/\ry\n"):
            with self.subTest(data=data), self.assertRaises(loop_paths.NotSet):
                loop_paths_files.plain_path(data, "gitdir: ", "p", "t")

    def test_a_file_that_vanishes_after_the_listing_is_not_a_refusal(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", top], check=True)
        gone = os.path.join(top, ".git", "objects", "info", "packs.lock")
        write(os.path.dirname(gone), "packs.lock", "")
        real = os.lstat

        def lstat(path, *args, **options):
            """Say the file is gone, as it is when another process removes it between the listing and the check."""
            if path == gone:
                raise FileNotFoundError(2, "No such file", path)
            return real(path, *args, **options)
        with mock.patch.object(os, "lstat", lstat):
            loop_paths_files.check_git_file_types(top)  # raises nothing

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes on this platform")
    def test_a_pipe_in_objects_info_is_still_refused(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", top], check=True)
        os.mkfifo(os.path.join(top, ".git", "objects", "info", "pipe"))
        with self.assertRaises(loop_paths.NotSet):
            loop_paths_files.check_git_file_types(top)


class Layout(unittest.TestCase):
    """The layout marker and split.md read through a BOM."""

    def folder(self):
        """Return a fresh folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return folder.name

    def test_a_bom_before_the_layout_marker_is_not_part_of_it(self):
        for text in (b"specs-layout: 2\n", b"\xef\xbb\xbfspecs-layout: 2\n"):
            folder = self.folder()
            with open(os.path.join(folder, ".layout"), "wb") as handle:
                handle.write(text)
            self.assertEqual(loop_paths_layout.layout_of(folder), 2, text)

    def test_a_wrong_layout_marker_is_still_refused_and_says_what_it_read(self):
        folder = self.folder()
        with open(os.path.join(folder, ".layout"), "wb") as handle:
            handle.write(b"\xef\xbb\xbfspecs-layout: 3\n")
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths_layout.layout_of(folder)
        self.assertIn("specs-layout: 3", str(caught.exception))

    def test_a_bom_before_the_kind_line_of_split_md_is_not_part_of_it(self):
        for text in (b"kind: project\n", b"\xef\xbb\xbfkind: single\n"):
            folder = self.folder()
            with open(os.path.join(folder, "split.md"), "wb") as handle:
                handle.write(text)
            self.assertEqual(loop_paths_layout.split_kind(folder), text.split(b"kind: ")[1].strip().decode())


class CloneWords(unittest.TestCase):
    """clone_destination reads the words before and after `clone`."""

    def test_a_config_env_or_namespace_before_clone_takes_its_value(self):
        for lead in (["--config-env", "user.name=FOO"], ["--namespace", "ns"], ["-c", "a=b"]):
            self.assertEqual(loop_paths_gitargs.clone_destination(["git", *lead, "clone", "src", "dest"], "/w"),
                             os.path.join("/w", "dest"), lead)

    def test_an_abbreviated_origin_takes_its_value_and_so_leaves_no_destination_in_the_records_case(self):
        argv = ["git", "clone", "--orig", "up", "src"]
        self.assertIsNone(loop_paths_gitargs.clone_destination(argv, "/w"))
        self.assertEqual(loop_paths_gitargs.clone_destination([*argv, "dst"], "/w"), os.path.join("/w", "dst"))

    def test_a_clone_with_no_such_option_is_read_as_before(self):
        for argv in (["git", "clone", "src", "dest"], ["git", "clone", "--bare", "--quiet", "src", "dest"],
                     ["git", "clone", "--origin", "up", "--depth", "1", "src", "dest"],
                     ["git", "clone", "--depth=1", "src", "dest"]):
            self.assertEqual(loop_paths_gitargs.clone_destination(argv, "/w"), os.path.join("/w", "dest"), argv)


class Headings(unittest.TestCase):
    """loop_md_text.section reads a heading as markdown does."""

    def test_the_headings_the_record_names_open_the_section(self):
        for heading in ("## Requirements", "## Requirements ##", "##  Requirements", " ## Requirements",
                        "\ufeff## Requirements", "## requirements", "## Requirements\t"):
            self.assertEqual(loop_md_text.section(f"{heading}\nR1\n## Other\nno\n", "Requirements"), ["R1"], heading)

    def test_what_is_no_such_heading_does_not_open_it_and_a_heading_of_the_same_level_still_ends_it(self):
        for heading in ("## Requirements x", "#hash", "### Requirements", "# Requirements", "##", "    ## Requirements"):
            self.assertEqual(loop_md_text.section(f"{heading}\nR1\n", "Requirements"), [], heading)
        self.assertEqual(loop_md_text.section("## Requirements\nR1\n#  Title\nR2\n", "Requirements"), ["R1"])
        self.assertEqual(loop_md_text.section("## Requirements\nR1\n### Sub\nR2\n", "Requirements"),
                         ["R1", "### Sub", "R2"])


if __name__ == "__main__":
    unittest.main()
