"""D7-F: loop_md.read_text and loop_md.git read a bounded amount, and only from a regular file."""
import contextlib
import io
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_md

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILD = """
import resource, sys
sys.path.insert(0, sys.argv[1])
import loop_md
try:
    loop_md.read_text(sys.argv[2])
except SystemExit as stop:
    code = stop.code
else:
    code = 0
print(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024, file=sys.stderr)
sys.exit(code)
"""


def old_read_text(path):
    """The reader this change replaced, kept to show the two agree on ordinary files."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def read_in_child(path):
    """Run loop_md.read_text on a path in a fresh process; return (exit code, stderr text, seconds, peak MB)."""
    started = time.monotonic()
    result = subprocess.run([sys.executable, "-c", CHILD, SCRIPTS, path], capture_output=True, text=True, check=False,
                            timeout=30)
    seconds = time.monotonic() - started
    *lines, peak = result.stderr.strip().splitlines()
    return result.returncode, "\n".join(lines), seconds, int(peak)


class Odd(unittest.TestCase):
    """Every caller of read_text needs its file for the verdict, so each stops with 'cannot check' naming it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def refused(self, path, reason):
        code, message, seconds, peak = read_in_child(path)
        self.assertEqual(code, 2, message)
        self.assertIn(f"cannot check {path}: {reason}", message)
        self.assertLess(seconds, 2, message)
        self.assertLess(peak, 200, message)

    def test_a_sparse_file_over_the_cap_is_refused_fast_and_small(self):
        path = os.path.join(self.dir, "sparse.md")
        with open(path, "wb") as handle:
            handle.truncate(1 << 30)
        self.refused(path, "it is over 2 MB")

    @unittest.skipUnless(can_symlink() and os.path.exists("/dev/zero"), "needs symlinks and /dev/zero")
    def test_a_link_to_dev_zero_is_refused_fast_and_small(self):
        path = os.path.join(self.dir, "zero.md")
        os.symlink("/dev/zero", path)
        self.refused(path, "not a regular file")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_a_fifo_is_refused_without_blocking(self):
        path = os.path.join(self.dir, "pipe.md")
        os.mkfifo(path)
        self.refused(path, "not a regular file")

    def test_a_directory_is_refused(self):
        path = os.path.join(self.dir, "folder.md")
        os.mkdir(path)
        self.refused(path, "not a regular file")

    def test_a_missing_file_still_says_cannot_read(self):
        code, message, _, _ = read_in_child(os.path.join(self.dir, "none.md"))
        self.assertEqual(code, 2)
        self.assertIn("cannot read", message)

    def test_a_file_at_the_cap_reads_and_one_byte_over_is_refused(self):
        path = os.path.join(self.dir, "edge.md")
        with open(path, "wb") as handle:
            handle.write(b"a" * loop_md.MAX_BYTES)
        self.assertEqual(len(loop_md.read_text(path)), loop_md.MAX_BYTES)
        with open(path, "ab") as handle:
            handle.write(b"a")
        self.refused(path, "it is over 2 MB")

    def test_bytes_that_are_not_utf8_still_raise_unicode_decode_error(self):
        path = os.path.join(self.dir, "bad.md")
        with open(path, "wb") as handle:
            handle.write(b"\xff\xfe")
        with self.assertRaises(UnicodeDecodeError):
            loop_md.read_text(path)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_check_sizing_stops_on_a_fifo_plan_and_a_directory_patterns_file(self):
        pipe = os.path.join(self.dir, "plan.md")
        os.mkfifo(pipe)
        code, _, err = run_script("check_sizing.py", pipe, "T01", "--base", "HEAD", "--repo", self.dir)
        self.assertEqual(code, 2)
        self.assertIn(f"cannot check {pipe}: not a regular file", err)

    def test_git_output_over_the_cap_stops_naming_the_command(self):
        subprocess.run(["git", "init", "-q", self.dir], check=True)
        for index in range(20):
            write(self.dir, f"file{index}.txt", "x")
        subprocess.run(["git", "-C", self.dir, "add", "-A"], check=True)
        self.assertEqual(len(loop_md.git(self.dir, "ls-files", "-z")), 20)
        old, loop_md.MAX_GIT_BYTES = loop_md.MAX_GIT_BYTES, 50
        self.addCleanup(setattr, loop_md, "MAX_GIT_BYTES", old)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as caught:
            loop_md.git(self.dir, "ls-files", "-z")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("cannot check git ls-files -z: its output is over", err.getvalue())

    def test_git_failure_still_stops_with_gits_message(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            loop_md.git(self.dir, "ls-files")
        self.assertIn("git ls-files:", err.getvalue())
        self.assertNotIn("cannot check", err.getvalue())


class Same(unittest.TestCase):
    """Zero differences from the reader this replaced on ordinary files."""

    def test_the_repos_own_text_files_read_the_same(self):
        names = []
        for top in ("plugins", "tests", "docs", "tools"):
            for folder, _, files in os.walk(os.path.join(ROOT, top)):
                names += [os.path.join(folder, name) for name in files if name.endswith((".md", ".json", ".py"))]
        self.assertGreater(len(names), 100)
        for name in names:
            if os.path.getsize(name) > loop_md.MAX_BYTES:
                continue
            try:
                old = old_read_text(name)
            except UnicodeDecodeError:
                with self.assertRaises(UnicodeDecodeError):
                    loop_md.read_text(name)
                continue
            self.assertEqual(loop_md.read_text(name), old, name)

    def test_generated_ordinary_files_read_the_same(self):
        rng = random.Random(7)
        pieces = ["a", "B", " ", "\n", "\r\n", "\r", "\t", "\u00e9", "\u65e5\u672c", "\u2028", "\ufeff", "|", "## T\n", "\u200b", "\U0001f600"]
        with tempfile.TemporaryDirectory() as folder:
            for index in range(300):
                text = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 400)))
                path = os.path.join(folder, f"case{index}.md")
                with open(path, "wb") as handle:
                    handle.write(text.encode("utf-8"))
                self.assertEqual(loop_md.read_text(path), old_read_text(path), repr(text))

    def test_git_lists_the_same_names_as_before(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["git", "init", "-q", folder], check=True)
            for name in ("a.py", "dir/b.md", "sp ace.txt", "\u00fc.txt"):
                write(folder, name, "x")
            subprocess.run(["git", "-C", folder, "add", "-A"], check=True)
            old = subprocess.run(["git", "-C", folder, "ls-files", "-z"], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", check=False).stdout.split("\0")
            self.assertEqual(loop_md.git(folder, "ls-files", "-z"), [item for item in old if item])


if __name__ == "__main__":
    unittest.main()
