"""Tests for deferral_ledger.py: every marker in the tracked files is listed with a status, and nothing is refused."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, SYMLINKS, run_script, write

sys.path.insert(0, SCRIPTS)
import deferral_ledger  # noqa: E402  pylint: disable=wrong-import-position

TOKEN = "loop" + "-defer"  # built from parts, so this tracked file holds no ledger row


def marker(leader, limit="one user at a time", trigger="a second user signs up", close=""):
    """Return one marker line with the leader and fields given."""
    return f"{leader} {TOKEN}: limit={limit}; trigger={trigger}{close}\n"


class Ledger(unittest.TestCase):
    """A temporary git repository whose tracked files hold markers."""

    def setUp(self):
        """Make an empty repository."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        """Run git in the repository."""
        subprocess.run(["git", "-C", self.repo, "-c", "core.autocrlf=false", *args], check=True, capture_output=True)

    def track(self, files):
        """Write the files and add them to the index."""
        for name, text in files.items():
            write(self.repo, name, text)
        self.git("add", "-A")

    def listing(self):
        """Return (exit code, rows, summary line, not-read lines) of a run on the repository."""
        code, out, err = run_script("deferral_ledger.py", "list", self.repo)
        lines = out.splitlines()
        unread = [line for line in err.splitlines() if line.startswith("not read: ")]
        return code, lines[:-1], lines[-1] if lines else "", unread

    def test_each_of_the_four_leaders_with_a_well_formed_marker_is_ok(self):
        self.track({"a.py": "x = 1\n" + marker("#"), "b.js": marker("//"), "c.sql": marker("--"),
                    "d.md": "# Title\n\n" + marker("<!--", close=" -->")})
        code, rows, summary, unread = self.listing()
        self.assertEqual(code, 0)
        fields = "\tok\tone user at a time\ta second user signs up"
        self.assertEqual(rows, ["a.py:2" + fields, "b.js:1" + fields, "c.sql:1" + fields, "d.md:3" + fields])
        self.assertEqual(summary, "markers: 4 (ok 4, no-trigger 0, no-limit 0, malformed 0); not read: 0")
        self.assertEqual(unread, [])

    def test_an_empty_trigger_is_no_trigger_and_an_empty_limit_is_no_limit(self):
        self.track({"a.py": marker("#", trigger="") + marker("#", trigger="   ") + marker("#", limit=" ")
                    + marker("#", limit="", trigger="")})
        code, rows, summary, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual(rows, ["a.py:1\tno-trigger\tone user at a time\t", "a.py:2\tno-trigger\tone user at a time\t",
                                "a.py:3\tno-limit\t\ta second user signs up", "a.py:4\tno-limit\t\t"])
        self.assertEqual(summary, "markers: 4 (ok 0, no-trigger 2, no-limit 2, malformed 0); not read: 0")

    def test_a_marker_after_code_a_block_comment_and_the_token_without_fields_are_malformed(self):
        self.track({"a.py": "x = 1  " + marker("#"), "b.css": marker("/*", close=" */"),
                    "c.py": f"# {TOKEN.upper()}\n", "d.sh": f"#\t{TOKEN}: trigger=x; limit=y\n"})
        code, rows, summary, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual(rows, ["a.py:1\tmalformed\t\t", "b.css:1\tmalformed\t\t", "c.py:1\tmalformed\t\t",
                                "d.sh:1\tmalformed\t\t"])
        self.assertEqual(summary, "markers: 4 (ok 0, no-trigger 0, no-limit 0, malformed 4); not read: 0")

    def test_the_bare_word_in_prose_or_code_is_not_a_row(self):
        self.track({"a.md": f"We {TOKEN} nothing here; the {TOKEN} marker is described elsewhere.\n",
                    "b.py": f'NAME = "{TOKEN}"  # the name\nPATTERN = r"#\\s*{TOKEN}"\n'})
        code, rows, summary, _ = self.listing()
        self.assertEqual((code, rows), (0, []))
        self.assertEqual(summary, "markers: 0 (ok 0, no-trigger 0, no-limit 0, malformed 0); not read: 0")

    def test_an_untracked_or_ignored_file_with_a_marker_is_not_listed(self):
        self.track({".gitignore": "ignored.py\n", "kept.py": marker("#")})
        write(self.repo, "untracked.py", marker("#"))
        write(self.repo, "ignored.py", marker("#"))
        code, rows, summary, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[0] for row in rows], ["kept.py:1"])
        self.assertTrue(summary.startswith("markers: 1 (ok 1,"), summary)

    def test_a_large_binary_or_non_utf8_file_is_not_read_and_the_run_goes_on(self):
        self.track({"a.py": marker("#"), "z.py": marker("#")})
        with open(os.path.join(self.repo, "big.txt"), "wb") as handle:
            handle.write(marker("#").encode() + b"x" * deferral_ledger.MAX_BYTES)
        with open(os.path.join(self.repo, "bin.dat"), "wb") as handle:
            handle.write(b"\0" + marker("#").encode())
        with open(os.path.join(self.repo, "latin.py"), "wb") as handle:
            handle.write(marker("#").encode() + b"caf\xe9\n")
        self.git("add", "-A")
        code, rows, summary, unread = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[0] for row in rows], ["a.py:1", "z.py:1"])
        self.assertEqual(sorted(unread), ["not read: big.txt: over 2 MB", "not read: bin.dat: binary",
                                          "not read: latin.py: not UTF-8"])
        self.assertEqual(summary, "markers: 2 (ok 2, no-trigger 0, no-limit 0, malformed 0); not read: 3")

    @SYMLINKS
    def test_a_tracked_symlink_is_not_followed(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = write(outside.name, "secret.py", marker("#"))
        self.track({"a.py": marker("#")})
        os.symlink(target, os.path.join(self.repo, "link.py"))
        self.git("add", "-A")
        code, rows, summary, unread = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[0] for row in rows], ["a.py:1"])
        self.assertEqual(unread, ["not read: link.py: not a regular file"])
        self.assertTrue(summary.endswith("; not read: 1"), summary)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_a_fifo_in_place_of_a_tracked_file_is_not_opened_and_the_run_goes_on(self):
        self.track({"a.py": marker("#"), "pipe.py": "x = 1\n", "z.py": marker("#")})
        os.remove(os.path.join(self.repo, "pipe.py"))
        os.mkfifo(os.path.join(self.repo, "pipe.py"))
        code, rows, summary, unread = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[0] for row in rows], ["a.py:1", "z.py:1"])
        self.assertEqual(unread, ["not read: pipe.py: not a regular file"])
        self.assertTrue(summary.endswith("; not read: 1"), summary)

    def test_a_control_character_in_a_field_prints_as_an_escape(self):
        self.track({"a.py": marker("#", limit="one\tuser\x1b[31m", trigger="bell\x07")})
        code, rows, _, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual(rows, ["a.py:1\tok\tone\\x09user\\x1b[31m\tbell\\x07"])

    def test_crlf_lines_are_numbered_as_lines(self):
        self.track({"a.py": "x = 1\r\n" + marker("#").replace("\n", "\r\n") * 2})
        code, rows, _, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[:2] for row in rows], [["a.py:2", "ok"], ["a.py:3", "ok"]])

    def test_the_exit_code_is_0_when_every_row_is_no_trigger(self):
        self.track({f"m{number}.py": marker("#", trigger="") for number in range(5)})
        code, rows, summary, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual(len(rows), 5)
        self.assertEqual(summary, "markers: 5 (ok 0, no-trigger 5, no-limit 0, malformed 0); not read: 0")

    def test_a_folder_in_no_work_tree_and_a_usage_error_exit_2(self):
        with tempfile.TemporaryDirectory() as plain:
            code, out, err = run_script("deferral_ledger.py", "list", plain, cwd=plain)
        self.assertEqual((code, out), (2, ""))
        self.assertIn(f"cannot list: {plain} is not a git work tree", err)
        self.assertEqual(run_script("deferral_ledger.py", "count", self.repo)[0], 2)
        self.assertEqual(run_script("deferral_ledger.py")[0], 2)

    def test_the_repo_defaults_to_the_current_folder(self):
        self.track({"a.py": marker("#")})
        code, out, _ = run_script("deferral_ledger.py", "list", cwd=self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("a.py:1\tok\t"), out)

    def test_past_the_run_deadline_every_file_left_is_not_read(self):
        self.track({"a.py": marker("#"), "b.py": marker("#")})
        out, err = io.StringIO(), io.StringIO()
        old = deferral_ledger.RUN_SECONDS
        deferral_ledger.RUN_SECONDS = -1
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = deferral_ledger.ledger(self.repo)
        finally:
            deferral_ledger.RUN_SECONDS = old
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "markers: 0 (ok 0, no-trigger 0, no-limit 0, malformed 0); not read: 2\n")
        self.assertEqual(err.getvalue().splitlines(), ["not read: a.py: run deadline", "not read: b.py: run deadline"])


if __name__ == "__main__":
    unittest.main()
