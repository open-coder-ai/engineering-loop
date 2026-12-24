"""Tests that folder_backend.py snapshots a plain folder, finds a rewritten record, and refuses what it cannot trust."""
import json
import os
import re
import shutil
import tempfile
import time
import unittest

from helpers import SCRIPTS, person_only, run_script

HASH = re.compile(r"^[0-9a-f]{64}$")


class Base(unittest.TestCase):
    """A project folder and a state folder, each in its own temporary folder."""

    def setUp(self):
        """Make the folders and a few files."""
        self.tmp = tempfile.mkdtemp(prefix="el-folder-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "project")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(os.path.join(self.root, "sub"))
        self.put("a.txt", "one\ntwo\n")
        self.put("sub/b.txt", "bee\n")

    def put(self, rel, text, binary=False):
        """Write a file under the project folder."""
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb" if binary else "w", encoding=None if binary else "utf-8", newline=None if binary else "") as out:  # as given: no CRLF on Windows
            out.write(text)

    def run_fb(self, *args):
        """Run folder_backend.py with the state folder; return (exit, stdout, stderr)."""
        return run_script("folder_backend.py", "--state", self.state, *args)

    def snap(self, label=None):
        """Take a snapshot, assert it worked, and return the head hash."""
        extra = ["--label", label] if label else []
        code, out, err = self.run_fb("snapshot", self.root, *extra)
        self.assertEqual((code, err), (0, ""), out)
        return self.head()

    def head(self):
        """Return the head hash."""
        code, out, err = self.run_fb("head")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out.strip(), HASH)
        return out.strip()

    def log_path(self):
        """Return the path of the chained log."""
        return os.path.join(self.state, "log.jsonl")

    def log_lines(self):
        """Return the log's lines as bytes without the newline."""
        with open(self.log_path(), "rb") as source:
            return source.read().split(b"\n")[:-1]

    def write_log(self, lines):
        """Replace the log with these lines."""
        with open(self.log_path(), "wb") as out:
            out.write(b"".join(line + b"\n" for line in lines))

    def blobs(self):
        """Return the paths of the stored copies."""
        folder = os.path.join(self.state, "blobs")
        return [os.path.join(folder, name) for name in sorted(os.listdir(folder))]


class Snapshot(Base):
    """snapshot and head."""

    @person_only
    def test_first_snapshot_stores_manifest_and_copies(self):
        """A snapshot records path, sha256, size and mode, and keeps a copy of each file by hash."""
        head = self.snap()
        self.assertEqual(len(self.log_lines()), 1)
        self.assertEqual(len(self.blobs()), 2)
        code, out, _ = self.run_fb("changed", "1", "1")
        self.assertEqual((code, out), (0, ""))
        self.assertRegex(head, HASH)
        manifests = os.listdir(os.path.join(self.state, "manifests"))
        self.assertEqual(len(manifests), 1)
        with open(os.path.join(self.state, "manifests", manifests[0]), encoding="utf-8") as source:
            files = json.load(source)
        self.assertEqual(sorted(files), ["a.txt", "sub/b.txt"])
        self.assertEqual(sorted(files["a.txt"]), ["mode", "sha256", "size"])
        self.assertEqual(files["a.txt"]["size"], 8)

    @person_only
    def test_second_snapshot_copies_only_changed_files(self):
        """An unchanged file is not copied again; a changed one adds one copy; the log chains."""
        self.snap()
        self.put("a.txt", "one\nTWO\n")
        self.snap()
        self.assertEqual(len(self.blobs()), 3)
        first, second = [json.loads(line) for line in self.log_lines()]
        self.assertEqual(first["prev"], "0" * 64)
        self.assertEqual((first["n"], second["n"]), (1, 2))
        self.assertRegex(second["prev"], HASH)

    @person_only
    def test_same_content_in_two_files_is_stored_once(self):
        """Copies are stored by hash, so equal bytes make one copy."""
        self.put("copy.txt", "bee\n")
        self.snap()
        self.assertEqual(len(self.blobs()), 2)

    @person_only
    def test_head_changes_with_each_snapshot(self):
        """The head hash moves when a snapshot is added."""
        first = self.snap()
        second = self.snap()
        self.assertNotEqual(first, second)

    def test_head_with_no_snapshot_is_refused(self):
        """No log, no head: exit 2 and one line."""
        code, out, err = self.run_fb("head")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.strip().splitlines()), 1)

    @person_only
    def test_state_folder_inside_the_root_is_ignored(self):
        """The state folder is never part of the manifest."""
        self.state = os.path.join(self.root, ".loop-state")
        self.snap()
        self.snap()
        code, out, err = self.run_fb("changed", "1", "2")
        self.assertEqual((code, out, err), (0, "", ""))

    @person_only
    def test_a_state_folder_that_is_the_root_does_not_snapshot_its_own_store(self):
        """C-O-10: with --state equal to the root, the log, manifests, blobs and lock are not part of the manifest."""
        self.state = self.root
        self.snap()
        self.snap()
        code, out, err = self.run_fb("changed", "1", "2")
        self.assertEqual((code, out, err), (0, "", ""))
        code, out, err = self.run_fb("diff", "1", "2")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("log.jsonl", out + self.run_fb("show", "2")[1])

    @person_only
    def test_symlink_pointing_outside_the_root_is_not_followed(self):
        """A link to a file or a folder outside the root is skipped: its target is never read or stored."""
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        secret = "outside-only-" + "x" * 12
        with open(os.path.join(outside, "secret.txt"), "w", encoding="utf-8") as out:
            out.write(secret)
        try:
            os.symlink(os.path.join(outside, "secret.txt"), os.path.join(self.root, "file-link"))
            os.symlink(outside, os.path.join(self.root, "dir-link"))
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        code, out, err = self.run_fb("snapshot", self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("skipped 2", out)
        for blob in self.blobs():
            with open(blob, "rb") as source:
                self.assertNotIn(secret.encode(), source.read())
        for name in os.listdir(os.path.join(self.state, "manifests")):
            with open(os.path.join(self.state, "manifests", name), encoding="utf-8") as source:
                text = source.read()
            self.assertNotIn("link", text)
            self.assertNotIn("secret.txt", text)

    @person_only
    def test_fifo_is_skipped_not_opened(self):
        """A named pipe would block a reader; it is skipped."""
        if not hasattr(os, "mkfifo"):
            self.skipTest("no named pipes here")
        os.mkfifo(os.path.join(self.root, "pipe"))
        code, out, err = self.run_fb("snapshot", self.root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("skipped 1", out)

    @person_only
    def test_file_over_the_byte_cap_cannot_be_checked(self):
        """A file above the cap ends the run with exit 2 and nothing is appended."""
        code, out, err = self.run_fb("snapshot", self.root, "--max-file-bytes", "4")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("a.txt", err)
        self.assertFalse(os.path.exists(self.log_path()))

    @person_only
    def test_entry_count_over_the_cap_cannot_be_checked(self):
        """More entries than the cap: exit 2."""
        code, _, err = self.run_fb("snapshot", self.root, "--max-entries", "1")
        self.assertEqual(code, 2)
        self.assertIn("entries", err)

    def test_missing_root_is_refused(self):
        """A root that is not a folder: exit 2."""
        code, _, err = self.run_fb("snapshot", os.path.join(self.tmp, "nope"))
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    @person_only
    def test_snapshot_refuses_to_extend_a_broken_chain(self):
        """A log whose chain is already broken is not appended to."""
        self.snap()
        self.snap()
        lines = self.log_lines()
        self.write_log([lines[1], lines[0]])
        code, _, err = self.run_fb("snapshot", self.root)
        self.assertEqual(code, 2)
        self.assertIn("log", err)


class Verify(Base):
    """verify, with the tamper cases."""

    def setUp(self):
        """Take three snapshots and keep the head after each."""
        super().setUp()
        self.heads = [self.snap()]
        self.put("a.txt", "one\nchanged\n")
        self.heads.append(self.snap())
        self.put("sub/c.txt", "see\n")
        self.heads.append(self.snap())

    def verify(self, anchor=None):
        """Run verify with the anchor given or the newest head."""
        return self.run_fb("verify", "--anchor", anchor or self.heads[-1])

    def assert_refused(self, anchor=None):
        """verify exits 2 with one line on stderr and nothing on stdout."""
        code, out, err = self.verify(anchor)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)

    @person_only
    def test_untouched_store_verifies(self):
        """An intact store reaches its anchor, and an older head is reached too."""
        for anchor in self.heads:
            code, out, err = self.verify(anchor)
            self.assertEqual((code, err), (0, ""))
            self.assertIn("pass: ", out)

    @person_only
    def test_without_an_anchor_the_limit_is_stated(self):
        """With no anchor verify checks the chain itself and says what that does not exclude."""
        code, out, err = self.run_fb("verify")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("no anchor", out)

    @person_only
    def test_edited_stored_copy(self):
        """Changing the bytes of a stored copy is found."""
        with open(self.blobs()[0], "ab") as out:
            out.write(b"x")
        self.assert_refused()

    @person_only
    def test_deleted_stored_copy(self):
        """A missing stored copy is found."""
        os.remove(self.blobs()[0])
        self.assert_refused()

    @person_only
    def test_edited_manifest(self):
        """Changing a manifest file is found."""
        folder = os.path.join(self.state, "manifests")
        path = os.path.join(folder, min(os.listdir(folder)))
        with open(path, "ab") as out:
            out.write(b" ")
        self.assert_refused()

    @person_only
    def test_edited_log_entry_in_the_middle(self):
        """Altering an entry breaks the next entry's link to it."""
        lines = self.log_lines()
        entry = json.loads(lines[1])
        entry["label"] = "forged"
        lines[1] = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()
        self.write_log(lines)
        self.assert_refused()

    @person_only
    def test_edited_last_log_entry(self):
        """Altering the last entry changes the head, so the kept anchor is no longer reached."""
        lines = self.log_lines()
        entry = json.loads(lines[2])
        entry["label"] = "forged"
        lines[2] = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()
        self.write_log(lines)
        self.assert_refused()

    @person_only
    def test_dropped_last_entry(self):
        """Dropping the last entry leaves a chain that does not reach the kept anchor."""
        self.write_log(self.log_lines()[:2])
        self.assert_refused()

    @person_only
    def test_dropped_last_entry_is_invisible_without_an_anchor(self):
        """The limit, pinned: with no anchor a clean truncation passes, which is why the anchor is kept."""
        self.write_log(self.log_lines()[:2])
        code, _, _ = self.run_fb("verify")
        self.assertEqual(code, 0)

    @person_only
    def test_two_swapped_entries(self):
        """Swapping two entries breaks the numbering and the links."""
        lines = self.log_lines()
        lines[0], lines[1] = lines[1], lines[0]
        self.write_log(lines)
        self.assert_refused()

    @person_only
    def test_whole_log_rewritten_without_the_kept_anchor(self):
        """A log rebuilt from scratch is valid inside but does not reach the head the person kept."""
        shutil.rmtree(self.state)
        self.snap()
        self.assert_refused()

    @person_only
    def test_partial_last_line(self):
        """A log cut in the middle of a line is refused."""
        with open(self.log_path(), "rb") as source:
            data = source.read()
        with open(self.log_path(), "wb") as out:
            out.write(data[:-20])
        self.assert_refused()

    @person_only
    def test_not_an_anchor(self):
        """An anchor that is not 64 hex digits is refused."""
        code, _, err = self.run_fb("verify", "--anchor", "abc")
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    @person_only
    def test_no_store_to_verify(self):
        """A state folder with no log: exit 2."""
        shutil.rmtree(self.state)
        self.assert_refused()


class Compare(Base):
    """changed and diff."""

    @person_only
    def test_changed_lists_added_removed_modified(self):
        """Added, removed and modified paths, sorted; a rename is one remove and one add."""
        self.put("gone.txt", "bye\n")
        self.put("old-name.txt", "same bytes\n")
        self.snap()
        os.remove(os.path.join(self.root, "gone.txt"))
        os.rename(os.path.join(self.root, "old-name.txt"), os.path.join(self.root, "new-name.txt"))
        self.put("a.txt", "one\nTWO\n")
        self.put("sub/new.txt", "fresh\n")
        self.snap()
        code, out, err = self.run_fb("changed", "1", "2")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), ["added new-name.txt", "added sub/new.txt", "removed gone.txt",
                                            "removed old-name.txt", "modified a.txt"])

    @person_only
    def test_changed_default_second_snapshot_is_the_latest(self):
        """With one snapshot given, the other side is the latest."""
        self.snap()
        self.put("sub/b.txt", "bee2\n")
        self.snap()
        code, out, _ = self.run_fb("changed", "1")
        self.assertEqual((code, out), (0, "modified sub/b.txt\n"))
        code, out, _ = self.run_fb("changed", "latest", "1")
        self.assertEqual((code, out), (0, "modified sub/b.txt\n"))

    @person_only
    def test_mode_change_is_a_change(self):
        """A permission change with the same bytes is reported."""
        if os.name == "nt":
            self.skipTest("no file modes here")
        self.snap()
        os.chmod(os.path.join(self.root, "a.txt"), 0o755)
        self.snap()
        code, out, _ = self.run_fb("changed", "1", "2")
        self.assertEqual((code, out), (0, "modified a.txt\n"))
        code, out, _ = self.run_fb("diff", "1", "2")
        self.assertIn("mode changed: a.txt", out)

    @person_only
    def test_unknown_snapshot_is_refused(self):
        """A snapshot number that does not exist: exit 2."""
        self.snap()
        for ref in ("0", "5", "x", "-1"):
            code, out, err = self.run_fb("changed", ref)
            self.assertEqual((code, out), (2, ""), ref)
            self.assertEqual(len(err.strip().splitlines()), 1)

    @person_only
    def test_changed_refuses_a_forged_manifest(self):
        """A manifest that no longer matches its log entry is not trusted."""
        self.snap()
        folder = os.path.join(self.state, "manifests")
        path = os.path.join(folder, os.listdir(folder)[0])
        with open(path, "w", encoding="utf-8") as out:
            out.write("{}")
        code, _, err = self.run_fb("changed", "1")
        self.assertEqual(code, 2)
        self.assertIn("manifest", err)

    @person_only
    def test_diff_text_is_a_unified_diff(self):
        """A changed text file shows its lines with difflib."""
        self.snap()
        self.put("a.txt", "one\nTWO\nthree\n")
        self.snap()
        code, out, err = self.run_fb("diff", "1", "2")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("--- a/a.txt", out)
        self.assertIn("+++ b/a.txt", out)
        self.assertIn("-two", out)
        self.assertIn("+TWO", out)
        self.assertIn("+three", out)

    @person_only
    def test_diff_binary_says_binary_changed(self):
        """A file with a NUL byte, or bytes that are not UTF-8, is not printed."""
        self.put("blob.bin", b"\x00\x01\x02", binary=True)
        self.put("latin.txt", b"caf\xe9\n", binary=True)
        self.snap()
        self.put("blob.bin", b"\x00\x01\x03", binary=True)
        self.put("latin.txt", b"caf\xe8\n", binary=True)
        self.snap()
        code, out, err = self.run_fb("diff", "1", "2")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("binary changed: blob.bin", out)
        self.assertIn("binary changed: latin.txt", out)
        self.assertNotIn("\x00", out)

    @person_only
    def test_diff_added_and_removed_text_files(self):
        """An added file shows as all added lines, a removed one as all removed lines."""
        self.snap()
        os.remove(os.path.join(self.root, "sub", "b.txt"))
        self.put("new.txt", "fresh\n")
        self.snap()
        code, out, _ = self.run_fb("diff", "1", "2")
        self.assertEqual(code, 0)
        self.assertIn("+fresh", out)
        self.assertIn("-bee", out)

    @person_only
    def test_diff_refuses_a_tampered_copy(self):
        """A stored copy that no longer matches its hash is never printed as content."""
        self.snap()
        self.put("a.txt", "one\nTWO\n")
        self.snap()
        for blob in self.blobs():
            with open(blob, "ab") as out:
                out.write(b"z")
        code, out, err = self.run_fb("diff", "1", "2")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.strip().splitlines()), 1)


class Checkout(Base):
    """checkout."""

    @person_only
    def test_checkout_restores_the_snapshot_into_an_empty_folder(self):
        """Every file comes back with its bytes; a later edit is not in the older snapshot."""
        self.snap()
        self.put("a.txt", "edited\n")
        self.snap()
        dest = os.path.join(self.tmp, "out")
        code, out, err = self.run_fb("checkout", "1", dest)
        self.assertEqual((code, err), (0, ""))
        with open(os.path.join(dest, "a.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "one\ntwo\n")
        with open(os.path.join(dest, "sub", "b.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "bee\n")
        self.assertIn("2 files", out)

    @person_only
    def test_checkout_into_an_existing_empty_folder(self):
        """An empty folder is accepted."""
        self.snap()
        dest = os.path.join(self.tmp, "out")
        os.makedirs(dest)
        code, _, err = self.run_fb("checkout", "1", dest)
        self.assertEqual((code, err), (0, ""))

    @person_only
    def test_checkout_restores_the_mode(self):
        """An executable stays executable."""
        if os.name == "nt":
            self.skipTest("no file modes here")
        os.chmod(os.path.join(self.root, "a.txt"), 0o750)
        self.snap()
        dest = os.path.join(self.tmp, "out")
        self.assertEqual(self.run_fb("checkout", "1", dest)[0], 0)
        self.assertEqual(os.stat(os.path.join(dest, "a.txt")).st_mode & 0o777, 0o750)

    @person_only
    def test_checkout_into_a_non_empty_folder_is_refused(self):
        """A folder that holds anything is refused, and nothing in it is touched."""
        self.snap()
        dest = os.path.join(self.tmp, "out")
        os.makedirs(dest)
        keep = os.path.join(dest, "keep.txt")
        with open(keep, "w", encoding="utf-8") as out:
            out.write("mine")
        code, out, err = self.run_fb("checkout", "1", dest)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertEqual(os.listdir(dest), ["keep.txt"])
        with open(keep, encoding="utf-8") as source:
            self.assertEqual(source.read(), "mine")

    @person_only
    def test_checkout_into_the_project_folder_is_refused(self):
        """The project folder holds files, so it is a non-empty destination."""
        self.snap()
        self.assertEqual(self.run_fb("checkout", "1", self.root)[0], 2)

    @person_only
    def test_checkout_onto_a_file_or_a_link_is_refused(self):
        """A destination that is a file or a symbolic link is refused."""
        self.snap()
        target = os.path.join(self.tmp, "afile")
        with open(target, "w", encoding="utf-8") as out:
            out.write("x")
        self.assertEqual(self.run_fb("checkout", "1", target)[0], 2)
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        link = os.path.join(self.tmp, "link")
        try:
            os.symlink(empty, link)
        except (OSError, NotImplementedError):
            return
        self.assertEqual(self.run_fb("checkout", "1", link)[0], 2)
        self.assertEqual(os.listdir(empty), [])

    @person_only
    def test_checkout_refuses_a_tampered_copy(self):
        """A stored copy that changed is not written out as the snapshot's file."""
        self.snap()
        with open(self.blobs()[0], "ab") as out:
            out.write(b"x")
        dest = os.path.join(self.tmp, "out")
        code, _, err = self.run_fb("checkout", "1", dest)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    @person_only
    def test_checkout_refuses_a_path_that_climbs_out(self):
        """A manifest naming ../x, checked by hash so it must also be forged in the log: still refused."""
        self.snap()
        folder = os.path.join(self.state, "manifests")
        old = os.path.join(folder, os.listdir(folder)[0])
        with open(old, encoding="utf-8") as source:
            files = json.load(source)
        files["../escape.txt"] = files.pop("a.txt")
        import hashlib
        data = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(data).hexdigest()
        with open(os.path.join(folder, digest + ".json"), "wb") as out:
            out.write(data)
        entry = json.loads(self.log_lines()[0])
        entry["manifest"] = digest
        self.write_log([json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()])
        dest = os.path.join(self.tmp, "deep", "out")
        code, _, err = self.run_fb("checkout", "1", dest)
        self.assertEqual(code, 2)
        self.assertIn("path", err)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "deep", "escape.txt")))


class Usage(Base):
    """The command line."""

    def test_state_folder_is_required(self):
        """No --state: argparse exit 2."""
        code, _, _ = run_script("folder_backend.py", "head")
        self.assertEqual(code, 2)

    def test_standard_library_only(self):
        """The script imports nothing outside the standard library but loop_md, the plugin's own console helper."""
        with open(os.path.join(SCRIPTS, "folder_backend.py"), encoding="utf-8") as source:
            text = source.read()
        names = set(re.findall(r"^(?:import|from) (\w+)", text, re.MULTILINE))
        import sys
        self.assertEqual(sorted(name for name in names if name not in sys.stdlib_module_names and name != "loop_md"), [])


class Ordinary(Base):
    """A control that refuses correct work has failed: ordinary folders must verify and round-trip."""

    @person_only
    def test_two_hundred_ordinary_folders_verify_and_round_trip(self):
        """200 generated folders: snapshot, verify with the anchor, checkout equals the folder; none is refused."""
        import contextlib
        import io
        import random
        import sys
        sys.path.insert(0, SCRIPTS)
        import folder_backend
        rng = random.Random(7)
        for case in range(200):
            proj = os.path.join(self.tmp, f"p{case}")
            state = os.path.join(self.tmp, f"s{case}")
            dest = os.path.join(self.tmp, f"o{case}")
            for index in range(rng.randint(1, 5)):
                path = os.path.join(proj, *[f"d{rng.randint(0, 2)}" for _ in range(rng.randint(0, 2))], f"f{index}.txt")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as out:
                    out.write(bytes(rng.randrange(256) for _ in range(rng.randint(0, 40))))
            head, said = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(said):
                with contextlib.redirect_stdout(said):
                    codes = [folder_backend.main(["--state", state, "snapshot", proj])]
                with contextlib.redirect_stdout(head):
                    codes.append(folder_backend.main(["--state", state, "head"]))
                with contextlib.redirect_stdout(said):
                    anchor = head.getvalue().strip()
                    codes.append(folder_backend.main(["--state", state, "verify", "--anchor", anchor]))
                    codes.append(folder_backend.main(["--state", state, "checkout", "1", dest]))
            self.assertEqual(codes, [0, 0, 0, 0], f"case {case}: {said.getvalue()}")
            for folder, _, names in os.walk(proj):
                for name in names:
                    other = os.path.join(dest, os.path.relpath(os.path.join(folder, name), proj))
                    with open(os.path.join(folder, name), "rb") as one, open(other, "rb") as two:
                        self.assertEqual(one.read(), two.read())


class Measured(Base):
    """Snapshot time and storage on at least 1,000 files, printed for the record."""

    @person_only
    def test_thousand_files(self):
        """Snapshot 1,200 files twice and report seconds and bytes stored; assert only that it works."""
        for index in range(1200):
            self.put(f"d{index % 20}/f{index}.txt", f"file {index}\n" * (1 + index % 7))
        start = time.monotonic()
        code, out, err = self.run_fb("snapshot", self.root)
        first = time.monotonic() - start
        self.assertEqual((code, err), (0, ""), out)
        start = time.monotonic()
        self.assertEqual(self.run_fb("snapshot", self.root)[0], 0)
        second = time.monotonic() - start
        size = 0
        for folder, _, names in os.walk(self.state):
            size += sum(os.path.getsize(os.path.join(folder, name)) for name in names)
        source = sum(os.path.getsize(os.path.join(folder, name)) for folder, _, names in os.walk(self.root)
                     for name in names)
        print(f"\nmeasured: 1200 files, {source} bytes of content; first snapshot {first:.2f} s, second (no change) "
              f"{second:.2f} s; state folder {size} bytes after two snapshots")
        self.assertEqual(len(self.blobs()), len({name for name in os.listdir(os.path.join(self.state, "blobs"))}))


class Unreadable(Base):
    """A regular file the backend cannot open is reported, never silently left out (review of PR 292)."""

    def run_unprivileged(self, *args):
        """Run folder_backend.py as a user that mode 000 binds: the current one, or `nobody` when running as root."""
        import subprocess
        import sys
        drop = None
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            def drop():
                """Give up root in the child so mode 000 means something."""
                os.setgroups([])
                os.setgid(65534)
                os.setuid(65534)
            for folder in (self.tmp, self.root, os.path.join(self.root, "sub")):
                os.chmod(folder, 0o755)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "folder_backend.py"), "--state", self.state, *args],
                              capture_output=True, text=True, check=False, preexec_fn=drop)
        return done.returncode, done.stdout, done.stderr

    def lock(self, rel="sub/locked.txt"):
        """Add a regular file nobody may read and return its path."""
        self.put(rel, "secret\n")
        path = os.path.join(self.root, *rel.split("/"))
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o644)
        return path

    @person_only
    def test_snapshot_names_the_unreadable_file(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        self.lock()
        os.makedirs(self.state, exist_ok=True)
        os.chmod(self.state, 0o777)
        code, _, err = self.run_unprivileged("snapshot", self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("unreadable", err)
        self.assertIn("sub/locked.txt", err)
        self.assertNotIn("Traceback", err)

    @person_only
    def test_the_log_entry_records_the_unreadable_path(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        self.lock()
        os.makedirs(self.state, exist_ok=True)
        os.chmod(self.state, 0o777)
        self.run_unprivileged("snapshot", self.root)
        entry = json.loads(self.log_lines()[0])
        self.assertEqual(entry["unreadable"], ["sub/locked.txt"])
        with open(os.path.join(self.state, "manifests", entry["manifest"] + ".json"), encoding="utf-8") as source:
            self.assertNotIn("sub/locked.txt", json.load(source))

    @person_only
    def test_changed_lists_it_as_unreadable(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        self.lock()
        os.makedirs(self.state, exist_ok=True)
        os.chmod(self.state, 0o777)
        self.run_unprivileged("snapshot", self.root)
        code, out, err = self.run_unprivileged("changed", "1")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("unreadable sub/locked.txt", out.splitlines())

    @person_only
    def test_a_readable_folder_logs_no_unreadable_key(self):
        self.snap()
        self.assertNotIn("unreadable", json.loads(self.log_lines()[0]))


if __name__ == "__main__":
    unittest.main()
