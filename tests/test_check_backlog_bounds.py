"""W2-01: check_backlog.py lists and reads the project folder bounded: tracked files, the mock folder, design/."""
import hashlib
import os
import random
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, can_symlink, write
from test_check_backlog import DESIGN, MOCK, PERSON, UI_BACKLOG, Folder, edit

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402

CAP = 800  # check_backlog.PACK_CAP: every listing of the project folder stops past it
MANY = 1_000_000  # the fake listing's length
DEADLINE = 20  # seconds a command may take before the test fails it as a hang
QUICK = 5  # seconds a stop must come within
FIFO = unittest.skipUnless(hasattr(os, "mkfifo"), "needs named pipes")
LINKS = unittest.skipUnless(can_symlink(), "needs symbolic links")
CHILD = """
import os, resource, sys, time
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
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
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


class Bounds(Folder):
    """Each place stops or skips quickly: never hangs on a pipe, never follows a link, never lists past the cap."""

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

    def child(self, place, folder, count=MANY):
        """Run one place against a lazy fake listing in a fresh process; return (code, seconds, peak MB, taken)."""
        done = subprocess.run([sys.executable, "-c", CHILD, SCRIPTS, folder, place, str(count)],
                              capture_output=True, text=True, check=False, timeout=DEADLINE)
        seconds, peak, taken = done.stderr.strip().splitlines()[-1].split()
        print(f"{place}: {count} fake entries, exit {done.returncode}, {seconds} s, peak {peak} MB, "
              f"{taken} consumed", file=sys.stderr)
        return done.returncode, float(seconds), int(peak), int(taken)

    # checks/: approve and verify-approval hash it
    @FIFO
    def test_a_fifo_under_checks_stops_approve_quickly(self):
        folder = self.build()
        os.mkfifo(os.path.join(folder, "checks", "fifo"))
        code, out, seconds = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {os.path.join(folder, 'checks', 'fifo')}: not a regular file", out)
        self.assertLess(seconds, QUICK)
        self.assertFalse(os.path.exists(os.path.join(folder, "approval.json")))

    @FIFO
    def test_a_fifo_under_checks_stops_verify_approval_quickly(self):
        folder = self.approved(self.build())
        os.mkfifo(os.path.join(folder, "checks", "fifo"))
        code, out, seconds = self.script("verify-approval", folder)
        self.assertEqual(code, 2, out)
        self.assertIn("not a regular file", out)
        self.assertLess(seconds, QUICK)

    @LINKS
    def test_a_link_loop_under_checks_is_not_read(self):
        folder = self.build()
        os.symlink("loop", os.path.join(folder, "checks", "loop"))
        code, out, seconds = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/loop: a symbolic link", out)
        self.assertIn("REFUSED: checks/loop: symbolic links are not allowed in the project folder", out)
        self.assertLess(seconds, QUICK)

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

    def test_one_over_the_cap_in_a_subfolder_stops_approve(self):
        folder = self.build()
        for number in range(CAP + 1):
            write(folder, f"notes/n{number}.txt", "x")
        code, out, seconds = self.script("approve", folder, "--by", "Ann")
        self.assertEqual(code, 2, out)
        self.assertIn(f"more than {CAP} entries", out)
        self.assertLess(seconds, QUICK)

    def test_a_million_fake_entries_stop_the_tracked_walk_past_the_cap(self):
        code, seconds, _, taken = self.child("tracked", os.path.join(self.build(), "checks"))
        self.assertEqual((code, taken), (2, CAP + 1))
        self.assertLess(seconds, QUICK)

    # design/: check walks it
    @FIFO
    def test_a_fifo_in_design_is_not_read_and_refused(self):
        folder = self.designed()
        os.mkfifo(os.path.join(folder, "design", "pipe"))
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
            found = check_backlog.design_findings(folder, {"G1", "G2"}, [])
        self.assertIn("design/dev0: is not a regular file (a pipe, a socket or a device), so it was not read", found)

    def test_one_over_the_cap_in_design_stops_check(self):
        folder = self.designed()
        for number in range(CAP + 1):
            write(folder, f"design/deep/d{number}.txt", "x")
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 2, out)
        self.assertIn(f"more than {CAP} entries", out)
        self.assertLess(seconds, QUICK)

    def test_a_million_fake_entries_stop_the_design_walk_past_the_cap(self):
        code, seconds, _, taken = self.child("design", os.path.join(self.designed(), "design"))
        self.assertEqual((code, taken), (2, CAP + 1))
        self.assertLess(seconds, QUICK)

    # the mock folder: the siblings listing and the mock's read
    @FIFO
    def test_a_fifo_beside_the_mock_is_not_read(self):
        folder = self.designed()
        os.mkfifo(os.path.join(folder, "design", "S2-help.html"))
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

    def test_a_mock_over_two_mb_stops_check(self):
        folder = self.designed()
        big = MOCK.replace("<h1>Keys</h1>", "<p>" + "a" * (2 * 1024 * 1024) + "</p><h1>Keys</h1>")
        write(folder, "design/S1-keys.html", big)
        code, out, seconds = self.script("check", folder)
        self.assertEqual(code, 2, out)
        self.assertIn("design/S1-keys.html: it is over 2 MB", out)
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
