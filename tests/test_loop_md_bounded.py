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
from unittest import mock

from helpers import SCRIPTS, RepoCase, can_symlink, run_script, stand_in, write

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
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
try:
    with open("/proc/self/status", encoding="ascii") as status:
        peak = next(int(line.split()[1]) // 1024 for line in status if line.startswith("VmHWM:"))
except (OSError, StopIteration, ValueError):
    pass
print(peak, file=sys.stderr)
sys.exit(code)
"""
CHILD_HOLDING = CHILD.replace("loop_md.read_text(sys.argv[2])", "held = bytearray(int(sys.argv[2]) * 1048576)")


def old_read_text(path):
    """The reader this change replaced, kept to show the two agree on ordinary files."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def read_in_child(path, child=CHILD):
    """Run loop_md.read_text on a path in a fresh process; return (exit code, stderr text, seconds, peak MB).

    On Linux the peak is the child's own VmHWM: ru_maxrss survives the exec and carries the test process's size at
    the fork, so a heavy module run earlier in the same shard would inflate it.
    """
    started = time.monotonic()
    result = subprocess.run([sys.executable, "-c", child, SCRIPTS, path], capture_output=True, text=True, check=False,
                            timeout=30)
    seconds = time.monotonic() - started
    *lines, peak = result.stderr.strip().splitlines()
    return result.returncode, "\n".join(lines), seconds, int(peak)


@unittest.skipUnless(sys.platform.startswith("linux"), "the child's own peak is read from /proc")
class Measure(unittest.TestCase):
    """The peak is the child's own: a heavy parent does not inflate it and a heavy child is still seen."""

    def test_a_child_that_really_holds_300_mb_reports_more_than_200(self):
        self.assertGreater(read_in_child("300", CHILD_HOLDING)[3], 200)

    def test_a_heavy_parent_does_not_inflate_the_childs_peak(self):
        weight = bytearray(400 * 1048576)
        weight[::4096] = b"x" * len(weight[::4096])
        self.assertLess(read_in_child("1", CHILD_HOLDING)[3], 200)
        del weight


class Odd(unittest.TestCase):
    """Every caller of read_text needs its file for the verdict: a directory, an over-cap file or a stalled pipe stops."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def refused(self, path, reason, limit=2):
        code, message, seconds, peak = read_in_child(path)
        self.assertEqual(code, 2, message)
        self.assertIn(f"cannot check {path}: {reason}", message)
        self.assertLess(seconds, limit, message)
        self.assertLess(peak, 200, message)

    def test_a_sparse_file_over_the_cap_is_refused_fast_and_small(self):
        path = os.path.join(self.dir, "sparse.md")
        with open(path, "wb") as handle:
            handle.truncate(1 << 30)
        self.refused(path, "it is over 2 MB")

    @unittest.skipUnless(can_symlink() and os.path.exists("/dev/zero"), "needs symlinks and /dev/zero")
    def test_a_link_to_dev_zero_stops_at_the_cap_fast_and_small(self):
        path = os.path.join(self.dir, "zero.md")
        os.symlink("/dev/zero", path)
        self.refused(path, "it is over 2 MB")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_a_fifo_nobody_writes_to_reads_as_empty_without_blocking(self):
        path = os.path.join(self.dir, "pipe.md")
        os.mkfifo(path)
        code, message, seconds, peak = read_in_child(path)
        self.assertEqual((code, message), (0, ""))
        self.assertLess(seconds, 2)
        self.assertLess(peak, 200)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_a_fifo_whose_writer_stalls_stops_at_the_five_second_deadline(self):
        path = os.path.join(self.dir, "stalled.md")
        os.mkfifo(path)
        writer = subprocess.Popen([sys.executable, "-c", "import sys, time; f = open(sys.argv[1], 'wb'); time.sleep(8)",
                                   path])
        self.addCleanup(writer.wait)
        self.addCleanup(writer.kill)
        time.sleep(0.5)
        code, message, seconds, peak = read_in_child(path)
        self.assertEqual(code, 2, message)
        self.assertIn(f"cannot check {path}: no data within 5 s", message)
        self.assertGreaterEqual(seconds, 4.9)
        self.assertLess(seconds, 7)
        self.assertLess(peak, 200)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_a_fifo_with_data_in_it_reads_what_was_sent(self):
        path = os.path.join(self.dir, "fed.md")
        os.mkfifo(path)
        keep = os.open(path, os.O_RDONLY | os.O_NONBLOCK)  # keeps the pipe's buffer alive after the writer closes
        self.addCleanup(os.close, keep)
        writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        os.write(writer, b"a\r\nb")
        os.close(writer)
        self.assertEqual(loop_md.read_text(path), "a\nb")

    def test_a_directory_is_refused(self):
        path = os.path.join(self.dir, "folder.md")
        os.mkdir(path)
        self.refused(path, "it is a directory")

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


@unittest.skipIf(os.name == "nt", "needs /dev/stdin and /dev/null")
class AsOnMain(RepoCase):
    """What main accepted (a plan on /dev/stdin, /dev/null as settings) gives the same exit code and output."""

    PLAN = ("# Plan\n\n### T01: a\n- Sizing: files [1: a.py] \u00b7 module [core] \u00b7 public interface [no] \u00b7 "
            "data or migration [no] \u00b7 config or CI [no] \u2192 [small]\n")

    def sizing(self, plan, *more, stdin=None):
        return run_script("check_sizing.py", plan, "T01", "--base", self.base, "--repo", self.repo, *more, stdin=stdin)

    def test_a_plan_on_stdin_gives_the_verdict_a_plan_file_gives(self):
        path = write(self.repo, "plan.md", self.PLAN)
        by_file = self.sizing(path)
        self.assertEqual(self.sizing("/dev/stdin", stdin=self.PLAN), by_file)
        self.assertEqual(by_file[0], 1)

    def test_dev_null_as_the_settings_file_gives_what_an_empty_one_gives(self):
        path = write(self.repo, "plan.md", self.PLAN)
        empty = write(self.repo, "empty-settings.md", "")
        self.assertEqual(self.sizing(path, "--settings", "/dev/null"), self.sizing(path, "--settings", empty))
        self.assertEqual(self.sizing(path, "--settings", "/dev/null")[0], 1)

    def test_a_fingerprint_read_from_dev_stdin_is_recorded(self):
        spec = os.path.join(self.repo, "spec")
        os.makedirs(spec)
        code, out, err = run_script("collect_run_summary.py", "fingerprint", spec, "--task", "T01", "--file",
                                    "/dev/stdin", stdin="FAILED x\n")
        self.assertEqual(code, 0, err)
        self.assertIn("recorded for T01", out)


class OverTwoMegabytes(RepoCase):
    """A lock or manifest over the cap leaves through stop(): a clean message, exit 2, no traceback."""

    def test_an_oversized_lock_and_manifest_stop_cleanly(self):
        spec = os.path.join(self.repo, "spec")
        big = write(spec, "tests-lock.json", " " * (loop_md.MAX_BYTES + 1))
        manifest = write(self.repo, "manifest.json", " " * (loop_md.MAX_BYTES + 1))
        for argv, path in ((("verify-lock", spec), big), (("check", "--manifest", manifest, "--repo", self.repo),
                                                         manifest)):
            code, _, err = run_script("check_tests_locked.py", *argv)
            self.assertEqual(code, 2, err)
            self.assertIn(f"cannot check {path}: it is over 2 MB", err)
            self.assertNotIn("Traceback", err)


@unittest.skipIf(os.name == "nt", "the stand-in git is a Python script run through its shebang")
class Names(unittest.TestCase):
    """loop_md.git has its own caps for a names list: 256 MB and 120 s, each named in the message when hit."""

    FAKE = "#!{python}\nimport os, sys, time\ntime.sleep(float(os.environ['FAKE_SLEEP']))\n" \
           "sys.stdout.buffer.write((b'n' * 15 + b'\\0') * int(os.environ['FAKE_NAMES']))\n"

    def run_git(self, names, sleep="0", caps=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        stand_in(folder.name, "git", self.FAKE)
        env = {"PATH": folder.name + os.pathsep + os.environ["PATH"], "FAKE_NAMES": str(names), "FAKE_SLEEP": sleep}
        old = loop_md.MAX_GIT_BYTES, loop_md.GIT_SECONDS
        self.addCleanup(lambda: setattr(loop_md, "MAX_GIT_BYTES", old[0]) or setattr(loop_md, "GIT_SECONDS", old[1]))
        loop_md.MAX_GIT_BYTES, loop_md.GIT_SECONDS = caps or old
        with mock.patch.dict(os.environ, env), contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                return loop_md.git(folder.name, "ls-files", "-z"), err.getvalue()
            except SystemExit as stop:
                return stop.code, err.getvalue()

    def test_the_real_caps_are_256_mb_and_120_s(self):
        self.assertEqual((loop_md.MAX_GIT_BYTES, loop_md.GIT_SECONDS), (256 * 1024 * 1024, 120))

    def test_a_list_exactly_at_the_cap_is_returned_whole_and_one_name_over_stops(self):
        found, _ = self.run_git(65536, caps=(1 << 20, 5))
        self.assertEqual(len(found), 65536)
        code, message = self.run_git(65537, caps=(1 << 20, 5))
        self.assertEqual(code, 2)
        self.assertIn("cannot check git ls-files -z: its output is over 1 MB", message)

    def test_a_run_over_the_deadline_stops_naming_it(self):
        code, message = self.run_git(1, sleep="3", caps=(1000, 1))
        self.assertEqual(code, 2)
        self.assertIn("cannot check git ls-files -z: it took over 1 s", message)

    def test_a_run_inside_the_deadline_is_returned(self):
        found, _ = self.run_git(3, sleep="0.2", caps=(1000, 5))
        self.assertEqual(len(found), 3)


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
