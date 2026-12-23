"""W2-01: check_backlog.py lists and reads the project folder bounded: tracked files, the mock folder, design/."""
import contextlib
import hashlib
import io
import json
import os
import random
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, can_symlink, write
from test_check_backlog import DESIGN, MOCK, PERSON, UI_BACKLOG, Folder

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
from helpers import person_only  # noqa: E402

CAP = 10_000  # check_backlog.WALK_CAP: a walk of the project folder stops past it
SMALL = 50  # the cap patched in for tests that build a real folder one over it
MANY = 1_000_000  # the fake listing's length
DEADLINE = 20  # seconds a command may take before the test fails it as a hang
QUICK = 5  # seconds a stop must come within
FIFO = unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
LINKS = unittest.skipUnless(can_symlink(), "needs symbolic links")
CHILD = helpers.PEAK_MB_SOURCE + """
import os, sys, time
from unittest import mock
sys.path.insert(0, sys.argv[1])
import check_backlog
taken = []
class Fake:
    def __init__(self, number):
        self.name = f"S{number}.html"
        self.path = os.path.join(sys.argv[2], self.name)
        taken.append(number)
    def is_dir(self, follow_symlinks=True):
        return False
class Listing:
    def __enter__(self):
        return (Fake(number) for number in range(int(sys.argv[4])))
    def __exit__(self, *error):
        return False
start = time.monotonic()
code = 0
with mock.patch.object(check_backlog.os, "scandir", return_value=Listing()):
    try:
        if sys.argv[3] == "tracked":
            check_backlog.tracked_files(sys.argv[2])
        elif sys.argv[3] == "mock":
            check_backlog.mock_findings(os.path.dirname(sys.argv[2]), "S1", "design/S1-keys.html")
        else:
            list(check_backlog.walked(sys.argv[2]))
    except SystemExit as stop:
        code = stop.code
peak = peak_mb()
print(f"{time.monotonic() - start:.3f} {peak} {len(taken)}", file=sys.stderr)
sys.exit(code)
"""


def old_tracked_files(folder):
    """The walk this change replaced (os.walk, every non-link name hashed), kept to show the two agree."""
    found, links = {}, []
    for root, dirs, names in os.walk(folder):
        links += [os.path.relpath(os.path.join(root, name), folder).replace(os.sep, "/")
                  for name in dirs + names if os.path.islink(os.path.join(root, name))]
        for name in names:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            if rel not in check_backlog.RUN_FILES and not os.path.islink(full):
                with open(full, "rb") as handle:
                    found[rel] = hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()
    return dict(sorted(found.items())), sorted(links)


def old_design_walk(folder):
    """The design/ walk this change replaced, as (relative path, link or not, file or not) in os.walk order."""
    inner, seen = os.path.join(folder, "design"), []
    for root, dirs, names in [] if os.path.islink(inner) else os.walk(inner):
        for name in dirs + names:
            full = os.path.join(root, name)
            seen.append((os.path.relpath(full, folder).replace(os.sep, "/"), os.path.islink(full),
                         os.path.isfile(full)))
    return seen


def new_design_walk(folder):
    """The same triple from the bounded walk."""
    inner, seen = os.path.join(folder, "design"), []
    for _, dirs, names in [] if os.path.islink(inner) or not os.path.isdir(inner) else check_backlog.walked(inner):
        for entry in dirs + names:
            seen.append((os.path.relpath(entry.path, folder).replace(os.sep, "/"), entry.is_symlink(),
                         not entry.is_symlink() and entry.is_file(follow_symlinks=False)))
    return seen


class Device:
    """A listing entry that says it is a character device, wrapping a real one."""

    def __init__(self, real):
        self.name, self.path, self.real = real.name, real.path, real

    def is_dir(self, follow_symlinks=True):
        return False

    def is_file(self, follow_symlinks=True):
        return False

    def is_symlink(self):
        return False

    def stat(self, follow_symlinks=True):
        return os.stat_result((stat.S_IFCHR | 0o600, 0, 0, 1, 0, 0, 0, 0, 0, 0))


class Listing:
    """A real os.scandir whose entry named 'dev0' reads as a character device."""

    def __init__(self, scandir, path):
        self.inner = scandir(path)

    def __enter__(self):
        self.inner.__enter__()
        return self

    def __exit__(self, *error):
        return self.inner.__exit__(*error)

    def __iter__(self):
        return self

    def __next__(self):
        entry = next(self.inner)
        return Device(entry) if entry.name == "dev0" else entry


class Runs(Folder):
    """Helpers: a designed folder, the script with a deadline, main in this process with a small cap."""

    def designed(self):
        """Build a folder with a design and its mock; return the project folder."""
        folder = self.build(design_md=DESIGN, backlog_md=UI_BACKLOG)
        write(folder, "design/S1-keys.html", MOCK)
        return folder

    def script(self, *words):
        """Run check_backlog.py with a deadline; return (exit code, stdout + stderr, seconds)."""
        start = time.monotonic()
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "check_backlog.py"), *words],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                              timeout=DEADLINE, env={**os.environ, **PERSON})
        return done.returncode, done.stdout + done.stderr, time.monotonic() - start

    def approved(self, folder):
        """Approve the folder (it must pass) and return it."""
        code, out, _ = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 0, out)
        return folder

    def in_process(self, *words, cap=SMALL):
        """Run check_backlog.main in this process with WALK_CAP patched; return (exit code, stdout + stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(check_backlog, "WALK_CAP", cap), mock.patch.dict(os.environ, PERSON), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = check_backlog.main(list(words))
            except SystemExit as stopped:
                code = stopped.code
        return code, out.getvalue() + err.getvalue()

    def approves_and_verifies(self, folder):
        """Approve, verify, and compare the hashes with main's whole-file read."""
        code, out, seconds = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.script("verify-approval", folder)[0], 0)
        with open(os.path.join(folder, "approval.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["files"], old_tracked_files(folder)[0])
        return seconds

    def child(self, place, folder, count=MANY):
        """Run one place against a lazy fake listing in a fresh process; return (code, seconds, peak MB, taken)."""
        done = subprocess.run([sys.executable, "-c", CHILD, SCRIPTS, folder, place, str(count)],
                              capture_output=True, text=True, check=False, timeout=DEADLINE)
        seconds, peak, taken = done.stderr.strip().splitlines()[-1].split()
        print(f"{place}: {count} fake entries, exit {done.returncode}, {seconds} s, peak {peak} MB, "
              f"{taken} consumed", file=sys.stderr)
        return done.returncode, float(seconds), int(peak), int(taken)



class Bounds(Runs):
    """Each place stops or skips quickly: never hangs on a pipe, never follows a link, never lists past the cap."""

    # checks/: approve and verify-approval hash it
    @person_only
    @FIFO
    def test_a_fifo_under_checks_stops_approve_quickly(self):
        folder = self.build()
        helpers.mkfifo(os.path.join(folder, "checks", "fifo"))
        code, out, seconds = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {os.path.join(folder, 'checks', 'fifo')}: not a regular file", out)
        self.assertLess(seconds, QUICK)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    @person_only
    @FIFO
    def test_a_fifo_under_checks_stops_verify_approval_quickly(self):
        folder = self.approved(self.build())
        helpers.mkfifo(os.path.join(folder, "checks", "fifo"))
        code, out, seconds = self.script("verify-approval", folder)
        self.assertEqual(code, 2, out)
        self.assertIn("not a regular file", out)
        self.assertLess(seconds, QUICK)

    @person_only
    @LINKS
    def test_a_link_loop_under_checks_is_not_read(self):
        folder = self.build()
        os.symlink("loop", os.path.join(folder, "checks", "loop"))
        code, out, seconds = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/loop: a symbolic link", out)
        self.assertIn("REFUSED: checks/loop: symbolic links are not allowed in the project folder", out)
        self.assertLess(seconds, QUICK)

    @person_only
    @LINKS
    def test_a_link_out_under_checks_is_not_read(self):
        folder = self.approved(self.build())
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(outside.name, "secret", "x")
        os.symlink(os.path.join(outside.name, "secret"), os.path.join(folder, "checks", "out"))
        code, out, seconds = self.script("verify-approval", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/out: a symbolic link", out)
        self.assertLess(seconds, QUICK)

    def test_a_device_under_checks_stops_without_being_opened(self):
        folder = self.build()
        write(folder, "checks/dev0", "x")
        scandir = os.scandir
        with mock.patch.object(check_backlog.os, "scandir", side_effect=lambda path: Listing(scandir, path)):
            with self.assertRaises(SystemExit) as stopped:
                check_backlog.tracked_files(folder)
        self.assertEqual(stopped.exception.code, 2)

    @person_only
    def test_one_over_the_cap_in_a_subfolder_stops_approve(self):
        folder = self.build()
        for number in range(SMALL + 1):
            write(folder, f"notes/n{number}.txt", "x")
        code, out = self.in_process("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {folder}: more than {SMALL} entries in it and its folders", out)

    def test_a_million_fake_entries_stop_the_tracked_walk_past_the_cap(self):
        code, seconds, _, taken = self.child("tracked", os.path.join(self.build(), "checks"))
        self.assertEqual((code, taken), (2, CAP + 1))
        self.assertLess(seconds, QUICK)

    # design/: check walks it
    @FIFO
    def test_a_fifo_in_design_is_not_read_and_refused(self):
        folder = self.designed()
        helpers.mkfifo(os.path.join(folder, "design", "pipe"))
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: design/pipe: not a regular file", out)
        self.assertIn("design/pipe: is not a regular file (a pipe, a socket or a device), so it was not read", out)
        self.assertLess(seconds, QUICK)

    @LINKS
    def test_a_link_loop_in_design_is_not_read(self):
        folder = self.designed()
        os.symlink("loop", os.path.join(folder, "design", "loop"))
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: design/loop: a symbolic link", out)
        self.assertLess(seconds, QUICK)

    @LINKS
    def test_a_link_out_in_design_is_not_read(self):
        folder = self.designed()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        os.mkdir(os.path.join(outside.name, "deep"))
        os.symlink(outside.name, os.path.join(folder, "design", "out"))
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: design/out: a symbolic link", out)
        self.assertNotIn("design/out/deep", out)
        self.assertLess(seconds, QUICK)

    def test_a_device_in_design_is_refused_without_being_opened(self):
        folder = self.designed()
        write(folder, "design/dev0", "x")
        scandir = os.scandir
        with mock.patch.object(check_backlog.os, "scandir", side_effect=lambda path: Listing(scandir, path)):
            found = check_backlog.design_findings(folder)
        self.assertIn("design/dev0: is not a regular file (a pipe, a socket or a device), so it was not read", found)

    def test_one_over_the_cap_in_design_stops_check(self):
        folder = self.designed()
        for number in range(SMALL + 1):
            write(folder, f"design/deep/d{number}.txt", "x")
        code, out = self.in_process("check", folder)
        self.assertEqual(code, 2, out)
        inner = os.path.join(folder, "design")
        self.assertIn(f"cannot check {inner}: more than {SMALL} entries in it and its folders", out)

    def test_a_million_fake_entries_stop_the_design_walk_past_the_cap(self):
        code, seconds, _, taken = self.child("design", os.path.join(self.designed(), "design"))
        self.assertEqual((code, taken), (2, CAP + 1))
        self.assertLess(seconds, QUICK)

    # the mock folder: the siblings listing and the mock's read
    @FIFO
    def test_a_fifo_beside_the_mock_is_not_read(self):
        folder = self.designed()
        helpers.mkfifo(os.path.join(folder, "design", "S2-help.html"))
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: design/S2-help.html: not a regular file", out)
        self.assertLess(seconds, QUICK)

    @LINKS
    def test_a_mock_that_is_a_link_loop_is_not_read(self):
        folder = self.designed()
        os.remove(os.path.join(folder, "design", "S1-keys.html"))
        os.symlink("S1-keys.html", os.path.join(folder, "design", "S1-keys.html"))
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: design/S1-keys.html: a symbolic link", out)
        self.assertLess(seconds, QUICK)

    @LINKS
    def test_a_mock_read_never_follows_a_link_put_in_its_place(self):
        folder = self.designed()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = write(outside.name, "secret.html", MOCK)
        link = os.path.join(folder, "design", "S9.html")
        os.symlink(target, link)
        with self.assertRaises(SystemExit) as stopped:
            check_backlog.read_bytes(link)
        self.assertEqual(stopped.exception.code, 2)

    @unittest.skipUnless(os.path.exists("/dev/null"), "needs /dev/null")
    def test_a_device_read_as_a_mock_or_a_hash_stops(self):
        with self.assertRaises(SystemExit) as stopped:
            check_backlog.read_bytes("/dev/null")
        self.assertEqual(stopped.exception.code, 2)

    def test_a_mock_over_the_mock_cap_stops_check(self):
        folder = self.designed()
        big = MOCK.replace("<h1>Keys</h1>", "<p>" + "a" * (8 * 1024 * 1024) + "</p><h1>Keys</h1>")
        write(folder, "design/S1-keys.html", big)
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 2, out)
        self.assertIn("design/S1-keys.html: a mock is parsed whole, and this one is over 8 MB", out.replace("\\", "/"))
        self.assertLess(seconds, QUICK)

    def test_a_million_fake_entries_stop_the_mock_listing_past_the_cap(self):
        code, seconds, _, taken = self.child("mock", os.path.join(self.designed(), "design"))
        self.assertEqual((code, taken), (2, CAP + 1))
        self.assertLess(seconds, QUICK)


def ordinary(root, number, rng):
    """Write an ordinary project folder (packs, notes, a design, CRLF, empty files) under root; return it."""
    from test_check_backlog import VALID  # noqa: PLC0415
    folder = os.path.join(root, f"p{number}", "project")
    files = dict(VALID)
    if rng.random() < 0.5:
        files.update({"design.md": DESIGN, "backlog.md": UI_BACKLOG, "design/S1-keys.html": MOCK})
    for index in range(rng.randint(0, 6)):
        files[f"checks/extra{index}.md"] = VALID["checks/model-gate.md"].replace("model-gate", f"extra{index}")
    for index in range(rng.randint(0, 8)):
        depth = "/".join(f"d{rng.randint(0, 2)}" for _ in range(rng.randint(0, 3)))
        files[f"notes/{depth}/n{index}.txt".replace("//", "/")] = rng.choice(["", "x\n", "a\r\nb\r\n", "é\n"])
    if rng.random() < 0.3:
        files["notes/approval.json"] = "{}\n"
    for name, text in files.items():
        path = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    return folder


def binary(size):
    """Return size bytes that do not compress or fold: random, with no CR."""
    return os.urandom(size).replace(b"\r", b"r")


def put(folder, name, data):
    """Write bytes under the folder, creating its folders."""
    path = os.path.join(folder, *name.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def sparse_truncate(path, size):
    """Truncate a file to `size`; on Windows mark it sparse first, so NTFS does not allocate and zero the whole length
    (the 1 TiB the test names came out as 29 GB on the hosted runner: a disk cost that is not what the test times)."""
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes
        call = ctypes.WinDLL("kernel32").DeviceIoControl
        call.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                         wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
        with open(path, "r+b") as handle:
            call(msvcrt.get_osfhandle(handle.fileno()), 0x900C4, None, 0, None, 0, ctypes.byref(wintypes.DWORD(0)),
                 None)  # FSCTL_SET_SPARSE; a refusal leaves the file as before
    os.truncate(path, size)


MB = 2 ** 20
# past the hash cap; on Windows only just, so a file NTFS did not keep sparse cannot fill the runner's disk
HUGE = check_backlog.HASH_CAP + 1 if os.name == "nt" else 2 ** 40
BIG_FILES = {  # review-217 H1: single files over 2 MB that main approved and verified
    "a 5 MB PNG": {"notes/mock.png": 5 * MB},
    "2 MB and 1 byte": {"notes/x.bin": 2 * MB + 1},
    "a 3 MB PDF": {"notes/spec.pdf": 3 * MB},
    "a 10 MB Figma export": {"notes/export.fig": 10 * MB},
    "a 20 MB video": {"notes/demo.mp4": 20 * MB},
    "a 4 MB zip": {"notes/archive.zip": 4 * MB},
    "a 2.5 MB JPEG": {"notes/shot.jpg": 5 * MB // 2},
    "a 2.1 MB PNG at the top": {"big.png": 21 * MB // 10},
}
MANY_FILES = {  # review-217 H1: over 800 entries across the walk (folders, files each)
    "1,000 files in 20 folders": (20, 50),
    "2,000 files in 40 folders": (40, 50),
    "400 and 400 in two folders": (2, 400),
    "801 files in one folder": (1, 801),
    "792 files in one folder": (1, 792),
    "791 files in one folder": (1, 791),
    "801 empty folders": (801, 0),
}


class Ordinary(Runs):
    """Review-217's 21 shapes that main approved and verified still approve and verify, with main's hashes."""

    @person_only
    def test_single_files_over_two_mb_are_hashed(self):
        for shape, files in BIG_FILES.items():
            with self.subTest(shape):
                folder = self.build()
                for name, size in files.items():
                    put(folder, name, binary(size))
                self.approves_and_verifies(folder)

    @person_only
    def test_text_files_over_two_mb_are_hashed_with_their_line_endings_folded(self):
        for shape, data in (("a 3 MB CSV", b"a,b,c\n" * (MB // 2)),
                            ("2 MB and 2 bytes of CRLF", b"x\r\n" * (2 * MB // 3 + 1))):
            with self.subTest(shape):
                folder = self.build()
                put(folder, "notes/data.txt", data)
                self.approves_and_verifies(folder)

    @person_only
    def test_a_sparse_three_mb_file_is_hashed(self):
        folder = self.build()
        put(folder, "notes/sparse.bin", b"")
        os.truncate(os.path.join(folder, "notes", "sparse.bin"), 3 * MB)
        self.approves_and_verifies(folder)

    @person_only
    def test_nine_hundred_files_and_a_lockfile_over_two_mb_are_hashed(self):
        folder = self.build()
        for number in range(900):
            put(folder, f"notes/f{number % 30}/n{number}.txt", b"x")
        put(folder, "notes/package-lock.json", b'{"a": 1}\n' * (22 * MB // 90))
        self.approves_and_verifies(folder)

    @person_only
    def test_many_entries_across_the_walk_are_hashed(self):
        for shape, (folders, each) in MANY_FILES.items():
            with self.subTest(shape):
                folder = self.build()
                for index in range(folders):
                    os.makedirs(os.path.join(folder, "notes", f"s{index:03}"))
                    for number in range(each):
                        put(folder, f"notes/s{index:03}/n{number}.txt", b"x")
                self.approves_and_verifies(folder)

    def test_mocks_over_two_mb_pass_check(self):
        image = "data:image/png;base64," + "A" * (3 * MB)
        for shape, mock_text in (("a mock of 2 MB and 100 bytes", MOCK.replace("<h1>Keys</h1>", "<p>" + "a" * (
                2 * MB + 100) + "</p><h1>Keys</h1>")), ("a mock with a 3 MB inline image", MOCK.replace(
                    "<h1>Keys</h1>", f'<img src="{image}" alt="keys"><h1>Keys</h1>'))):
            with self.subTest(shape):
                folder = self.designed()
                write(folder, "design/S1-keys.html", mock_text)
                code, out, _ = self.script("check", folder)
                self.assertEqual(code, 0, out)


class Edges(Runs):
    """The run's own files never push a folder approve accepted over the cap; messages name the root, escaped."""

    def at_the_cap(self):
        """Build a folder whose walk holds exactly SMALL entries; return it."""
        folder = self.build()
        counted = sum(len(dirs) + len(names) for _, dirs, names in os.walk(folder))
        for number in range(SMALL - counted - 1):
            write(folder, f"notes/n{number}.txt", "x")
        return folder

    @person_only
    def test_a_folder_at_the_cap_approves_and_verifies(self):
        folder = self.at_the_cap()
        self.assertEqual(self.in_process("approve", folder, "--by", "Ann")[0], 0)
        code, out = self.in_process("verify-approval", folder)
        self.assertEqual(code, 0, out)

    @person_only
    def test_the_run_files_do_not_push_an_approved_folder_over_the_cap(self):
        folder = self.at_the_cap()
        self.assertEqual(self.in_process("approve", folder, "--by", "Ann")[0], 0)
        for name in ("status.json", "status.md", "tests-lock.json"):
            write(folder, name, "{}\n")
        code, out = self.in_process("verify-approval", folder)
        self.assertEqual(code, 0, out)

    @person_only
    def test_one_entry_over_the_cap_stops_approve_naming_the_root(self):
        folder = self.at_the_cap()
        write(folder, "notes/one-more.txt", "x")
        code, out = self.in_process("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {folder}: more than {SMALL} entries in it and its folders", out)
        self.assertNotIn(os.path.join(folder, "notes") + ":", out)

    @person_only
    @FIFO
    def test_a_name_with_control_characters_cannot_forge_a_line(self):
        folder = self.build()
        name = "\x1b[2J\x1b[31mX\nerror: fake\r.txt"
        helpers.mkfifo(os.path.join(folder, "checks", name))
        code, out, _ = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertNotIn("\x1b", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith("error: fake")], out)
        self.assertIn("\\x1b[2J\\x1b[31mX\\nerror: fake\\r.txt", out)

    @person_only
    @LINKS
    def test_a_link_name_with_control_characters_is_escaped(self):
        if os.name == "nt":
            self.skipTest("a name with a control character cannot exist on Windows (shown() is tested on its own)")
        folder = self.build()
        os.symlink("x", os.path.join(folder, "checks", "\x1b]0;title\x07link"))
        code, out, _ = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 1, out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)
        self.assertIn("not read: checks/\\x1b]0;title\\x07link: a symbolic link", out)

    def test_a_file_that_is_not_the_one_listed_is_not_hashed(self):
        folder = self.build()
        path = os.path.join(folder, "brief.md")

        class Swapped:
            def stat(self, follow_symlinks=True):
                return os.stat_result((0, os.stat(path).st_ino + 1, 0, 1, 0, 0, 0, 0, 0, 0))

            def inode(self):
                return os.stat(path).st_ino + 1

        with self.assertRaises(SystemExit) as stopped:
            check_backlog.sha256(path, Swapped())
        self.assertEqual(stopped.exception.code, 2)

    @person_only
    def test_files_past_the_hash_cap_stop_the_walk_without_reading(self):
        folder = self.build()
        put(folder, "notes/huge.bin", b"")
        sparse_truncate(os.path.join(folder, "notes", "huge.bin"), HUGE)
        with self.reads_of(os.path.join(folder, "notes", "huge.bin")) as read:  # work done, on every system
            start = time.monotonic()  # and seconds, which a read the count does not see would still spend
            code, out = self.in_process("approve", folder, "--by", "Ann")
            seconds = time.monotonic() - start
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {folder}: its files pass 1 GiB", out)
        self.assertEqual(read, [], self.sizes(os.path.join(folder, "notes"), "huge.bin"))
        if os.name != "nt":  # a hosted Windows machine takes over 11 s for the calls around it
            self.assertLess(seconds, QUICK, self.sizes(os.path.join(folder, "notes"), "huge.bin"))
    @contextlib.contextmanager
    def reads_of(self, path):
        """Yield a list that gets every os.read of the file while the block runs; it is known by its size, which no
        other file here has (Windows may not report one device number for a path and for a descriptor)."""
        wanted, found, real = os.stat(path).st_size, [], os.read

        def read(descriptor, size):
            if os.fstat(descriptor).st_size == wanted:
                found.append(size)
            return real(descriptor, size)

        with mock.patch.object(os, "read", read):
            yield found

    def sizes(self, folder, name):
        """Return what the listing and what lstat say a file's size is, and how long an open of it takes, as one line."""
        entry = next(entry for entry in os.scandir(folder) if entry.name == name)
        start = time.monotonic()
        os.close(os.open(entry.path, os.O_RDONLY | getattr(os, "O_BINARY", 0)))
        return (f"listing size {entry.stat(follow_symlinks=False).st_size}, lstat size {os.lstat(entry.path).st_size}, "
                f"an open takes {time.monotonic() - start:.1f} s")

    def test_the_listing_says_the_size_a_file_was_truncated_to(self):
        """Records, where this system can say, whether a listing holds a file's current size (the failure names both)."""
        folder = self.build()
        put(folder, "notes/grown.bin", b"")
        path = os.path.join(folder, "notes", "grown.bin")
        sparse_truncate(path, HUGE)
        entry = next(entry for entry in os.scandir(os.path.dirname(path)) if entry.name == "grown.bin")
        self.assertEqual(entry.stat(follow_symlinks=False).st_size, os.lstat(path).st_size,
                         f"listing {entry.stat(follow_symlinks=False).st_size}, lstat {os.lstat(path).st_size}")

    @person_only
    def test_a_file_the_listing_says_is_past_the_hash_cap_is_never_opened(self):
        folder = self.build()
        put(folder, "notes/big.bin", b"x" * 60_000)
        real, opened = check_backlog.opened, []

        def watching(path, *args, **kwargs):
            opened.append(os.path.basename(path))
            return real(path, *args, **kwargs)

        with mock.patch.object(check_backlog, "HASH_CAP", 50_000), mock.patch.object(check_backlog, "opened", watching):
            code, out = self.in_process("approve", folder, "--by", "Ann", cap=CAP)
        self.assertEqual(code, 2, out)
        self.assertIn("its files pass", out)
        self.assertNotIn("big.bin", opened)

    @person_only
    def test_a_real_folder_at_the_real_cap_approves_and_verifies(self):
        folder = self.build()
        counted = sum(len(dirs) + len(names) for _, dirs, names in os.walk(folder))
        for number in range(CAP - counted - 11):
            put(folder, f"notes/s{number % 10}/n{number}.txt", b"x")
        self.assertEqual(sum(len(dirs) + len(names) for _, dirs, names in os.walk(folder)), CAP)
        self.approves_and_verifies(folder)
        for name in ("status.json", "status.md", "tests-lock.json"):
            write(folder, name, "{}\n")
        self.assertEqual(self.script("verify-approval", folder)[0], 0)

    @person_only
    def test_verify_approval_walks_and_hashes_the_folder_once(self):
        """A pass is counted from the walk that compared it; a second walk hashed every file again (on Windows the
        20 s the real-cap folder is given went on opening each file twice)."""
        folder = self.build()
        self.assertEqual(self.script("approve", folder, "--by", "Ann")[0], 0)
        with mock.patch.object(check_backlog, "tracked_files", wraps=check_backlog.tracked_files) as walked, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(check_backlog.verify(folder), 0)
        self.assertEqual(walked.call_count, 1)
        self.assertRegex(out.getvalue(), r"pass \(\d+ file\(s\) match")

    @person_only
    def test_approve_never_writes_a_record_verify_cannot_read(self):
        folder = self.build()
        for number in range(CAP - 20):
            put(folder, f"notes/{'n' * 200}{number}.txt", b"x")
        code, out, _ = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn("the approval record would be over 2 MB", out)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    def test_a_crlf_split_between_two_pieces_hashes_as_one_read(self):
        folder = self.build()
        for data in (b"a" * (MB - 1) + b"\r\nb", b"\r" * (MB + 3) + b"\n", b"a" * MB + b"\r", b"\r\n" * MB):
            put(folder, "notes/edge.txt", data)
            path = os.path.join(folder, "notes", "edge.txt")
            self.assertEqual(check_backlog.sha256(path), hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest())


class FollowUps(Runs):
    """W2-53: a cap names its remedy, the identity check sees a swapped folder, no traceback, names escaped."""

    def at_the_cap_plus_one(self):
        """Build a folder whose walk holds SMALL + 1 entries; return it."""
        folder = self.build()
        counted = sum(len(dirs) + len(names) for _, dirs, names in os.walk(folder))
        for number in range(SMALL - counted + 1):
            write(folder, f"notes/n{number}.txt", "x")
        return folder

    def swap_for_a_link(self, folder, hook, after_listing_of):
        """Run approve with a hook: once `after_listing_of` is listed, notes/ is swapped for a link to a twin outside."""
        put(folder, "notes/a.txt", b"inside")
        outside = os.path.join(os.path.dirname(folder), "outside")
        put(outside, "a.txt", b"outside")
        real, swapped = os.path.join(folder, "notes"), []
        original = check_backlog.__dict__[hook]

        def swapping(*args, **kwargs):
            result = original(*args, **kwargs)
            if not swapped and (kwargs.get("label") or args[0]) == (folder if after_listing_of == "top" else real):
                swapped.append(True)
                os.rename(real, real + "-aside")
                os.symlink(outside, real)
            return result

        with mock.patch.object(check_backlog, hook, swapping):
            code, out = self.in_process("approve", folder, "--by", "Ann", cap=CAP)
        self.assertTrue(swapped)
        return code, out

    @person_only
    @LINKS
    def test_a_spec_folder_reached_through_a_link_is_read_on_either_walk(self):
        """L4 finding 1: the folder asked for may itself be a link or junction; only what is listed below is checked."""
        folder = self.build()
        linked = os.path.join(os.path.dirname(folder), "spec-link")
        os.symlink(folder, linked)
        for fd_walk in (True, False) if check_backlog.FD_WALK else (False,):
            with self.subTest(fd_walk=fd_walk), mock.patch.object(check_backlog, "FD_WALK", fd_walk):
                code, out = self.in_process("approve", linked, "--by", "Ann", cap=CAP)
                self.assertEqual(code, 0, out)
                self.assertNotIn("changed while it was read", out)

    @LINKS
    def test_a_subfolder_swapped_for_a_link_before_it_is_listed_is_not_walked(self):
        folder = self.build()
        code, out = self.swap_for_a_link(folder, "listed", "top")
        self.assertEqual(code, 2, out)
        self.assertIn("it changed while it was read", out)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    @person_only
    @LINKS
    def test_a_folder_swapped_for_a_link_while_its_files_are_hashed_records_the_inside_files(self):
        folder = self.build()
        code, out = self.swap_for_a_link(folder, "listed", "notes")
        if not check_backlog.FD_WALK:  # a walk by path has no folder descriptor to keep reading the inside
            self.assertEqual(code, 2, out)
            self.assertIn("it changed while it was read", out)
            return
        self.assertEqual(code, 0, out)
        with open(os.path.join(folder, "approval.json"), encoding="utf-8") as handle:
            recorded = json.load(handle)["files"]["notes/a.txt"]
        self.assertEqual(recorded, hashlib.sha256(b"inside").hexdigest())

    @person_only
    @LINKS
    def test_a_walk_by_path_refuses_a_subfolder_swapped_for_a_link_after_its_parent_was_listed(self):
        with mock.patch.object(check_backlog, "FD_WALK", False):
            code, out = self.swap_for_a_link(self.build(), "listed", "top")
        self.assertEqual(code, 2, out)
        self.assertIn("it changed while it was read", out)

    @person_only
    @LINKS
    def test_a_walk_by_path_refuses_files_read_through_a_folder_swapped_for_a_link(self):
        folder = self.build()
        with mock.patch.object(check_backlog, "FD_WALK", False):
            code, out = self.swap_for_a_link(folder, "listed", "notes")
        self.assertEqual(code, 2, out)
        self.assertIn("it changed while it was read", out)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    @LINKS
    def test_an_open_that_cannot_refuse_a_link_still_does_not_read_one(self):
        folder = self.designed()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        link = os.path.join(folder, "design", "S9.html")
        os.symlink(write(outside.name, "secret.html", MOCK), link)
        with mock.patch.object(check_backlog.links, "NOFOLLOW", 0), self.assertRaises(SystemExit) as stopped:
            check_backlog.read_bytes(link)
        self.assertEqual(stopped.exception.code, 2)

    @person_only
    def test_a_file_saved_by_rename_between_listing_and_hashing_is_not_refused(self):
        folder = self.build()
        for number in range(3):
            put(folder, f"notes/n{number}.txt", b"old")
        original, saved = check_backlog.sha256, []

        def saving(path, entry=None, budget=None, dir_fd=None):
            if not saved and path.endswith("n2.txt"):  # n0 and n1 are hashed first; the save lands on n2
                saved.append(True)
                put(folder, "notes/n2.tmp", b"new")
                os.replace(os.path.join(folder, "notes", "n2.tmp"), path)
            return original(path, entry, budget, dir_fd)

        with mock.patch.object(check_backlog, "sha256", saving):
            code, out = self.in_process("approve", folder, "--by", "Ann", cap=CAP)
        self.assertEqual(code, 0, out)

    def test_a_device_number_that_differs_from_the_listed_one_is_refused(self):
        folder = self.build()
        path = os.path.join(folder, "brief.md")

        class Elsewhere:
            def stat(self, follow_symlinks=True):
                real = os.stat(path)
                return os.stat_result((0, real.st_ino, real.st_dev + 1, 1, 0, 0, 0, 0, 0, 0))

            def inode(self):
                return os.stat(path).st_ino

        with self.assertRaises(SystemExit) as stopped:
            check_backlog.sha256(path, Elsewhere())
        self.assertEqual(stopped.exception.code, 2)

    def test_names_with_bidi_zero_width_and_c1_characters_are_escaped(self):
        for name in ("\u202eevil\x9bcsi", "a\u2066b\u200bc", "x\x9b31m"):
            shown = check_backlog.shown(name)
            self.assertTrue(shown.isascii(), shown)
        self.assertEqual(check_backlog.shown("\u202e\x9b\u200b"), "\\u202e\\x9b\\u200b")
        self.assertEqual(check_backlog.shown("plain \u00e9 name.md"), "plain \u00e9 name.md")

    @person_only
    def test_a_name_added_after_approval_with_bidi_and_c1_is_escaped_in_the_finding(self):
        folder = self.approved(self.build())
        put(folder, "notes/\u202eevil\x9bcsi", b"x")
        code, out, _ = self.script("verify-approval", folder)
        self.assertEqual(code, 1, out)
        self.assertNotIn("\u202e", out)
        self.assertNotIn("\x9b", out)
        self.assertIn("notes/\\u202eevil\\x9bcsi was added after approval", out)

    def test_a_file_that_vanishes_after_the_listing_stops_instead_of_a_traceback(self):
        folder = self.build()
        path = os.path.join(folder, "brief.md")

        class Gone:
            def stat(self, follow_symlinks=True):
                raise FileNotFoundError(2, "No such file or directory")

        with self.assertRaises(SystemExit) as stopped:
            check_backlog.sha256(path, Gone())
        self.assertEqual(stopped.exception.code, 2)

    def test_a_file_bigger_than_the_budget_is_never_read(self):
        folder = self.build()
        put(folder, "notes/big.bin", b"x" * 60_000)
        path = os.path.join(folder, "notes", "big.bin")
        with mock.patch.object(check_backlog.os, "read", side_effect=AssertionError("read")):
            with self.assertRaises(SystemExit) as stopped:
                check_backlog.sha256(path, None, {"left": 10, "root": folder})
        self.assertEqual(stopped.exception.code, 2)

    @person_only
    def test_the_walk_cap_message_names_the_folder_the_cap_and_what_to_move(self):
        folder = self.at_the_cap_plus_one()
        code, out = self.in_process("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {folder}: more than {SMALL} entries in it and its folders; "
                      f"{check_backlog.MOVE_OUT}", out)

    @person_only
    def test_the_hash_cap_message_names_the_folder_the_file_and_what_to_move(self):
        folder = self.build()
        with mock.patch.object(check_backlog, "HASH_CAP", 10):
            code, out = self.in_process("approve", folder, "--by", "Ann", cap=CAP)
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {folder}: its files pass 0 GiB (the walk was at ", out)
        self.assertIn("); " + check_backlog.MOVE_OUT, out)

    def test_the_mock_cap_message_says_what_to_do(self):
        folder = self.designed()
        with mock.patch.object(check_backlog, "MOCK_CAP", 10):
            code, out = self.in_process("check", folder, cap=CAP)
        self.assertEqual(code, 2, out)
        self.assertIn("a mock is parsed whole, and this one is over 0 MB; cut it down or split it", out)

    def test_a_check_pack_name_with_control_characters_cannot_forge_a_finding_line(self):
        if os.name == "nt":
            self.skipTest("a name with a control character cannot exist on Windows (shown() is tested on its own)")
        folder = self.build()
        os.makedirs(os.path.join(folder, "checks", "\x1b[2Jbad\nerror: fake.md"))
        code, out, _ = self.script("check", folder)
        self.assertEqual(code, 1, out)
        self.assertNotIn("\x1b", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith("error: fake")], out)
        self.assertIn("checks/\\x1b[2Jbad\\nerror: fake.md: is a directory", out)

    @person_only
    def test_a_name_added_after_approval_is_escaped_in_the_finding(self):
        if os.name == "nt":
            self.skipTest("a name with a control character cannot exist on Windows (shown() is tested on its own)")
        folder = self.approved(self.build())
        put(folder, "notes/\x1b]0;t\x07\nerror: fake.txt", b"x")
        code, out, _ = self.script("verify-approval", folder)
        self.assertEqual(code, 1, out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith("error: fake")], out)
        self.assertIn("notes/\\x1b]0;t\\x07\\nerror: fake.txt was added after approval", out)


class SameAsBefore(unittest.TestCase):
    """On ordinary folders the bounded walk hashes and lists exactly what os.walk did."""

    def test_two_hundred_ordinary_folders_give_the_same_hashes_and_design_walk(self):
        rng = random.Random(201)
        differences = refused = 0
        with tempfile.TemporaryDirectory() as root:
            for number in range(200):
                folder = ordinary(root, number, rng)
                try:
                    new = check_backlog.tracked_files(folder)
                except SystemExit:
                    refused += 1
                    continue
                differences += new != old_tracked_files(folder)
                differences += new_design_walk(folder) != old_design_walk(folder)
        print(f"200 ordinary folders: {differences} differences, {refused} refused", file=sys.stderr)
        self.assertEqual((differences, refused), (0, 0))


if __name__ == "__main__":
    unittest.main()
