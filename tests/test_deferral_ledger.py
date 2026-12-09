"""Tests for deferral_ledger.py: every marker in the tracked files is listed with a status, and nothing is refused."""
import contextlib
import hashlib
import io
import os
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, can_symlink, run_script, write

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
        target = write(outside.name, "far.py", marker("#"))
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

    def test_a_promisor_remote_in_the_scanned_repos_config_runs_no_command(self):
        self.track({"in/a.py": marker("#"), "out/b.py": "x = 1\n"})
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "one")
        self.git("sparse-checkout", "init", "--cone", "--sparse-index")
        self.git("sparse-checkout", "set", "in")
        tree = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD:out"], check=True, capture_output=True,
                              text=True).stdout.strip()
        os.remove(os.path.join(self.repo, ".git", "objects", tree[:2], tree[2:]))
        pwned = os.path.join(self.repo, "..", os.path.basename(self.repo) + "-pwned")
        self.addCleanup(lambda: os.path.exists(pwned) and os.remove(pwned))
        for key, value in (("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                           ("remote.origin.partialclonefilter", "blob:none"), ("remote.origin.url", self.repo),
                           ("remote.origin.uploadpack", f"touch '{pwned}';:")):
            self.git("config", key, value)
        code, rows, summary, _ = self.listing()
        self.assertFalse(os.path.exists(pwned))
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[:2] for row in rows], [["in/a.py:1", "ok"]])
        self.assertTrue(summary.startswith("markers: 1 (ok 1,"), summary)

    def test_spaces_after_trigger_take_linear_time(self):
        self.track({"a.py": f"# {TOKEN}: limit=a; trigger=" + " " * 200_000 + ";\n"})
        started = time.monotonic()
        code, rows, _, _ = self.listing()
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual((code, rows), (0, ["a.py:1\tmalformed\t\t"]))
        started = time.monotonic()
        self.assertEqual(deferral_ledger.status(f"# {TOKEN}: limit=a; trigger=b" + " " * 4_000 + "-->"),
                         ("ok", "a", "b"))
        self.assertTrue(deferral_ledger.GRAMMAR.match(f"# {TOKEN}: limit=a; trigger=b" + " " * 200_000 + "-->"))
        self.assertIsNone(deferral_ledger.GRAMMAR.match(f"# {TOKEN}: limit=a; trigger=" + " " * 200_000 + ";"))
        self.assertLess(time.monotonic() - started, 1.0)

    def test_a_row_longer_than_the_line_cap_is_malformed(self):
        line = f"# {TOKEN}: limit=a; trigger=" + "b" * deferral_ledger.MAX_LINE
        self.assertEqual(deferral_ledger.status(line), ("malformed", "", ""))
        self.assertEqual(deferral_ledger.status(line[:deferral_ledger.MAX_LINE])[0], "ok")

    def test_the_grammar_reads_the_closer_and_the_trailing_spaces_as_the_note_does(self):
        cases = {"trigger=b -->": "b", "trigger=b --> tail": "b --> tail", "trigger=b": "b", "trigger=-->": "",
                 "trigger=b -->-->": "b -->", "trigger= b \t": "b", "trigger=b --> ": "b"}
        for tail, trigger in cases.items():
            found = deferral_ledger.status(f"<!-- {TOKEN}: limit= a ; {tail}")
            self.assertEqual(found, ("ok" if trigger else "no-trigger", "a", trigger), tail)

    def test_a_path_out_of_the_work_tree_is_not_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        away = write(outside.name, "far.py", marker("#", limit="FAR-AWAY"))
        self.track({"a.py": marker("#"), "d/far.py": "x = 1\n"})
        self.write_index([("a.py", marker("#")), ("d/far.py", "x = 1\n"),
                          (os.path.relpath(away, self.repo), "x = 1\n"), (away, "x = 1\n")])
        if can_symlink():
            os.remove(os.path.join(self.repo, "d", "far.py"))
            os.rmdir(os.path.join(self.repo, "d"))
            os.symlink(outside.name, os.path.join(self.repo, "d"))
        code, out, err = run_script("deferral_ledger.py", "list", self.repo)
        self.assertEqual(code, 0)
        self.assertNotIn("FAR-AWAY", out)
        self.assertEqual(out.splitlines()[0].split("\t")[:2], ["a.py:1", "ok"])
        refused = [line for line in err.splitlines() if line.endswith(": outside the work tree")]
        self.assertEqual(len(refused), 3 if can_symlink() else 2, err)

    def write_index(self, entries):
        """Replace the index with a version 2 index of the entries given, unchecked, as a crafted repo could."""
        body = b""
        for name, text in entries:
            blob = subprocess.run(["git", "-C", self.repo, "hash-object", "-w", "--stdin"], input=text.encode(),
                                  check=True, capture_output=True).stdout.strip()
            path = name.encode()
            entry = struct.pack(">10I", 0, 0, 0, 0, 0, 0, 0o100644, 0, 0, len(text)) + bytes.fromhex(blob.decode())
            entry += struct.pack(">H", min(len(path), 0xFFF)) + path
            body += entry + b"\0" * (8 - len(entry) % 8)
        data = b"DIRC" + struct.pack(">II", 2, len(entries)) + body
        with open(os.path.join(self.repo, ".git", "index"), "wb") as handle:
            handle.write(data + hashlib.sha1(data).digest())

    def test_a_conflicted_file_is_listed_once(self):
        self.track({"a.py": "x = 1\n"})
        commit = ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-am")
        self.git(*commit[:-1], "-m", "base")
        self.git("checkout", "-q", "-b", "side")
        self.track({"a.py": marker("#", limit="side")})
        self.git(*commit, "side")
        self.git("checkout", "-q", "main")
        self.track({"a.py": marker("#", limit="main")})
        self.git(*commit, "main")
        subprocess.run(["git", "-C", self.repo, *commit[:2], *commit[2:4], "merge", "-q", "side"], capture_output=True,
                       check=False)
        stages = subprocess.run(["git", "-C", self.repo, "ls-files", "-u"], capture_output=True, check=True, text=True)
        self.assertEqual(len(stages.stdout.splitlines()), 3, stages.stdout)
        code, rows, summary, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual(len(rows), 2, rows)
        self.assertTrue(summary.startswith("markers: 2 "), summary)

    def test_a_name_that_is_not_utf8_is_read_and_printed_escaped(self):
        try:
            with open(os.path.join(os.fsencode(self.repo), b"bad\xff.py"), "wb") as handle:
                handle.write(marker("#").encode())
        except OSError:
            self.skipTest("this file system refuses a name that is not UTF-8")
        self.track({"z.py": marker("#")})
        code, rows, summary, unread = self.listing()
        self.assertEqual((code, unread), (0, []))
        self.assertEqual([row.split("\t")[:2] for row in rows], [["bad\\xff.py:1", "ok"], ["z.py:1", "ok"]])
        self.assertTrue(summary.startswith("markers: 2 (ok 2,"), summary)

    def test_a_non_ascii_name_under_an_ascii_locale_lists_every_file(self):
        self.track({"a.py": marker("#"), "日本.py": marker("#"), "z.py": marker("#")})
        code, out, _ = run_script("deferral_ledger.py", "list", self.repo, env={"LC_ALL": "C", "PYTHONUTF8": "0"})
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 4, out)
        self.assertTrue(out.splitlines()[-1].startswith("markers: 3 (ok 3,"), out)

    def test_bidi_and_line_separator_characters_print_as_escapes(self):
        self.track({"a‮.py": marker("#", limit="x y", trigger="z‮w⁦")})
        code, rows, _, _ = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual(rows, ["a\\u202e.py:1\tok\tx\\u2028y\tz\\u202ew\\u2066"])

    def promisor(self, out_on_disk):
        """Make the repo a sparse-index clone of a promisor remote whose upload-pack command makes a file; return it."""
        self.track({"in/a.py": marker("#"), "out/b.py": "x = 1\n"})
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "one")
        self.git("sparse-checkout", "init", "--cone", "--sparse-index")
        self.git("sparse-checkout", "set", "in")
        tree = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD:out"], check=True, capture_output=True,
                              text=True).stdout.strip()
        os.remove(os.path.join(self.repo, ".git", "objects", tree[:2], tree[2:]))
        if out_on_disk:
            write(self.repo, "out/untracked.txt", "x\n")
        made = os.path.join(os.path.dirname(self.repo), os.path.basename(self.repo) + "-made")
        self.addCleanup(lambda: os.path.exists(made) and os.remove(made))
        for key, value in (("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                           ("remote.origin.partialclonefilter", "blob:none"), ("remote.origin.url", self.repo),
                           ("remote.origin.uploadpack", f"touch '{made}';:")):
            self.git("config", key, value)
        return made

    def test_a_promisor_remote_runs_no_command_when_the_sparse_folder_is_on_disk(self):
        made = self.promisor(out_on_disk=True)
        code, rows, _, _ = self.listing()
        self.assertFalse(os.path.exists(made))
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[:2] for row in rows], [["in/a.py:1", "ok"]])

    def test_a_sparse_folder_is_listed_as_itself_and_not_expanded(self):
        made = self.promisor(out_on_disk=False)
        code, rows, summary, unread = self.listing()
        self.assertFalse(os.path.exists(made))
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[:2] for row in rows], [["in/a.py:1", "ok"]])
        self.assertEqual([line.split(": ")[1] for line in unread], ["out/"])
        self.assertTrue(summary.endswith("; not read: 1"), summary)

    @SYMLINKS
    def test_a_worktree_set_to_the_root_by_the_repos_config_does_not_widen_what_is_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(outside.name, "far.py", marker("#", limit="FAR-AWAY"))
        os.symlink(os.path.realpath(outside.name), os.path.join(self.repo, "d"))
        self.write_index([(os.path.join(self.repo, "d", "far.py").lstrip(os.sep), "x = 1\n")])
        self.git("config", "core.worktree", os.sep)
        code, out, err = run_script("deferral_ledger.py", "list", self.repo)
        self.assertEqual(code, 0)
        self.assertNotIn("FAR-AWAY", out)
        self.assertEqual(err.splitlines(), ["not read: d/far.py: outside the work tree"])

    def test_a_repo_under_a_folder_whose_name_holds_a_newline_is_listed(self):
        if os.name == "nt":
            self.skipTest("a file name cannot hold a newline on Windows")
        parent = os.path.join(self.repo, "nl\nname")
        os.mkdir(parent)
        inner = os.path.join(parent, "repo")
        subprocess.run(["git", "init", "-q", inner], check=True, capture_output=True)
        write(inner, "a.py", marker("#"))
        subprocess.run(["git", "-C", inner, "add", "-A"], check=True, capture_output=True)
        code, out, _ = run_script("deferral_ledger.py", "list", inner)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("a.py:1\tok\t"), out)

    def test_a_backslash_is_an_ordinary_character_in_a_posix_name(self):
        if os.name == "nt":
            self.skipTest("a backslash separates folders on Windows")
        self.track({"..\\up.py": marker("#"), "a\\..\\b.py": marker("#")})
        code, rows, summary, unread = self.listing()
        self.assertEqual((code, unread), (0, []))
        self.assertEqual(sorted(row.split("\t")[1] for row in rows), ["ok", "ok"])
        self.assertTrue(summary.startswith("markers: 2 (ok 2,"), summary)

    def test_a_run_leaves_the_environment_of_the_process_as_it_was(self):
        """Lazy fetch is switched off for each git start (loop_md.read_env), never by setting it for the process."""
        self.track({"a.py": marker("#")})
        with mock.patch.dict(os.environ):  # restores the process's own environment, whatever an earlier test left
            os.environ.pop("GIT_NO_LAZY_FETCH", None)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                deferral_ledger.ledger(self.repo)
            self.assertNotIn("GIT_NO_LAZY_FETCH", os.environ)

    def test_the_run_deadline_stops_a_file_between_rows(self):
        self.track({"a.py": marker("#") * 5, "b.py": marker("#")})
        ticks = iter(range(100))
        out, err = io.StringIO(), io.StringIO()
        old_time, old_seconds = deferral_ledger.time, deferral_ledger.RUN_SECONDS
        deferral_ledger.time, deferral_ledger.RUN_SECONDS = types.SimpleNamespace(monotonic=lambda: next(ticks)), 3
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = deferral_ledger.ledger(self.repo)
        finally:
            deferral_ledger.time, deferral_ledger.RUN_SECONDS = old_time, old_seconds
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[0] for row in out.getvalue().splitlines()[:-1]], ["a.py:1", "a.py:2"])
        self.assertEqual(err.getvalue().splitlines(), ["not read: a.py: run deadline at line 3",
                                                       "not read: b.py: run deadline"])
        self.assertTrue(out.getvalue().splitlines()[-1].startswith("markers: 2 (ok 2,"), out.getvalue())

    @SYMLINKS
    def test_a_folder_swapped_for_a_link_after_the_check_is_not_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(outside.name, "far.py", marker("#", limit="FAR-AWAY"))
        self.track({"a.py": marker("#"), "d/far.py": marker("#", limit="NEAR")})
        checked = deferral_ledger.outside

        def check_then_swap(top, full, name, parents):
            """Pass the check on the real folder, then swap it for a link out, as a racing writer could."""
            found = checked(top, full, name, parents)
            if name == b"d/far.py":
                os.rename(os.path.join(self.repo, "d"), os.path.join(self.repo, "d-moved"))
                os.symlink(os.path.realpath(outside.name), os.path.join(self.repo, "d"))
            return found

        out, err = io.StringIO(), io.StringIO()
        deferral_ledger.outside = check_then_swap
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = deferral_ledger.ledger(self.repo)
        finally:
            deferral_ledger.outside = checked
        self.assertEqual(code, 0)
        self.assertNotIn("FAR-AWAY", out.getvalue())
        self.assertEqual([row.split("\t")[0] for row in out.getvalue().splitlines()[:-1]], ["a.py:1"])
        self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())
        self.assertTrue(err.getvalue().startswith("not read: d/far.py: "), err.getvalue())

    def test_an_absolute_name_or_a_dotdot_part_is_refused_even_when_it_lands_inside(self):
        self.track({"a.py": marker("#"), "d/b.py": "x = 1\n"})
        self.write_index([("a.py", marker("#")), ("d/b.py", "x = 1\n"), ("d/../a.py", marker("#")),
                          (os.path.join(self.repo, "a.py"), marker("#"))])
        code, rows, summary, unread = self.listing()
        self.assertEqual(code, 0)
        self.assertEqual([row.split("\t")[0] for row in rows], ["a.py:1"])
        self.assertEqual(sorted(line.rsplit(": ", 1)[1] for line in unread), ["outside the work tree"] * 2)
        self.assertTrue(summary.startswith("markers: 1 (ok 1,"), summary)

    def test_a_platform_that_cannot_open_below_a_folder_descriptor_lists_nothing_and_says_why(self):
        self.track({"a.py": marker("#")})
        able = deferral_ledger.can_open_below
        out, err = io.StringIO(), io.StringIO()
        deferral_ledger.can_open_below = lambda: False
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as end:
                deferral_ledger.ledger(self.repo)
        finally:
            deferral_ledger.can_open_below = able
        self.assertEqual((end.exception.code, out.getvalue()), (2, ""))
        self.assertEqual(err.getvalue().splitlines(), ["error: cannot list: this platform cannot open a file without "
                                                       "following links (no dir_fd), so nothing is read"])


if __name__ == "__main__":
    unittest.main()
