"""G-07: the listing of project check packs in check_backlog.py is bounded and reads only regular files."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, can_symlink, run_script, write
from test_check_backlog import PACK, PERSON, Folder

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402

REAL_PACKS = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "checks")
CAP = 800  # the largest real pack folder (8 entries) times 100
MANY = 1_000_000  # the fake listing's length
CHILD = """
import resource, sys, time
sys.path.insert(0, sys.argv[1])
import check_backlog
start = time.monotonic()
try:
    check_backlog.pack_findings(sys.argv[2])
except SystemExit as stop:
    code = stop.code
else:
    code = 0
print(f"{time.monotonic() - start:.3f} {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}", file=sys.stderr)
sys.exit(code)
"""


def old_pack_findings(folder):
    """The listing this change replaced, kept to show the two agree on ordinary folders."""
    findings, names = [], set()
    pack_dir = os.path.join(folder, "checks")
    for name in sorted(os.listdir(pack_dir)) if os.path.isdir(pack_dir) else []:
        if not name.endswith(".md"):
            continue
        names.add(name[: -len(".md")])
        text = check_backlog.read_text(os.path.join(pack_dir, name))
        have = {line[3:].strip().lower() for line in text.splitlines() if line.startswith("## ")}
        findings += [f"checks/{name}: section '## {title}' is missing (a pack has {', '.join(check_backlog.PACK_SECTIONS)})"
                     for title in check_backlog.PACK_SECTIONS if title.lower() not in have]
    return findings, names


class Listing(Folder):
    """pack_findings stops, or skips with a 'not read:' line, instead of hanging or reading what it should not."""

    def setUp(self):
        self.folder = self.build()
        self.packs = os.path.join(self.folder, "checks")

    def run_in_child(self, folder):
        """Run pack_findings in a fresh process; return (exit code, stderr lines, seconds, peak MB)."""
        done = subprocess.run([sys.executable, "-c", CHILD, SCRIPTS, folder], capture_output=True, text=True,
                              check=False, timeout=120)
        *lines, last = done.stderr.strip().splitlines()
        seconds, peak = last.split()
        return done.returncode, lines, float(seconds), int(peak)

    def test_the_cap_is_a_hundred_times_the_real_folder(self):
        real = len(os.listdir(REAL_PACKS))
        self.assertEqual((real, check_backlog.PACK_CAP), (8, real * 100))

    def test_a_real_folder_one_over_the_cap_stops_naming_the_folder_and_the_cap(self):
        for number in range(CAP + 1):
            write(self.folder, f"checks/p{number}.txt", "x")
        code, lines, seconds, peak = self.run_in_child(self.folder)
        self.assertEqual(code, 2, lines)
        self.assertIn(f"cannot check {self.packs}: more than {CAP} entries", "\n".join(lines))
        self.assertLess(seconds, 2)

    def test_a_million_fake_entries_are_not_consumed_past_the_cap_plus_one(self):
        taken = []

        class Fake:
            def __init__(self, number):
                self.name = f"p{number}.txt"
                taken.append(number)

        class Listing:
            def __enter__(self):
                return (Fake(number) for number in range(MANY))

            def __exit__(self, *error):
                return False

        with mock.patch.object(check_backlog.os, "scandir", return_value=Listing()):
            with self.assertRaises(SystemExit) as stopped:
                check_backlog.pack_entries(self.packs)
        self.assertEqual((stopped.exception.code, len(taken)), (2, CAP + 1))

    def test_a_folder_at_the_cap_still_passes(self):
        for number in range(CAP - 1):
            write(self.folder, f"checks/p{number}.txt", "x")
        self.assertEqual(self.check(self.folder)[0], 0)

    def test_a_fifo_is_skipped_with_a_not_read_line(self):
        os.mkfifo(os.path.join(self.packs, "fifo.md"))
        code, out = self.check(self.folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/fifo.md: not a regular file", out)
        self.assertIn("checks/fifo.md: is not a regular file (a pipe or a device), so it was not read", out)

    @unittest.skipUnless(can_symlink(), "needs symbolic links")
    def test_a_link_loop_is_skipped_with_a_not_read_line(self):
        os.symlink("loop.md", os.path.join(self.packs, "loop.md"))
        code, out = self.check(self.folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/loop.md: not a regular file", out)
        self.assertIn("checks/loop.md: symbolic links are not allowed in the project folder", out)

    @unittest.skipUnless(can_symlink(), "needs symbolic links")
    def test_a_link_out_is_not_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(outside.name, "secret.md", "# no sections\n")
        os.symlink(os.path.join(outside.name, "secret.md"), os.path.join(self.packs, "out.md"))
        code, out = self.check(self.folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/out.md: not a regular file", out)
        self.assertIn("checks/out.md: symbolic links are not allowed in the project folder", out)
        self.assertNotIn("section", out)

    @unittest.skipUnless(can_symlink(), "needs symbolic links")
    def test_a_checks_folder_that_links_out_is_cannot_check(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(outside.name, "x.md", PACK)
        os.rename(self.packs, self.packs + "-held")
        os.symlink(outside.name, self.packs)
        code, out = self.check(self.folder)
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot check {self.packs}: it is a link out of {self.folder}", out)

    @unittest.skipUnless(can_symlink(), "needs symbolic links")
    def test_a_rule_naming_a_linked_pack_is_told_the_entry_is_a_link(self):
        os.rename(os.path.join(self.packs, "model-gate.md"), os.path.join(self.folder, "real.md"))
        os.symlink(os.path.join(self.folder, "real.md"), os.path.join(self.packs, "model-gate.md"))
        code, out = self.check(self.folder)
        self.assertEqual(code, 1, out)
        self.assertIn("checks/model-gate.md: symbolic links are not allowed in the project folder", out)

    @unittest.skipUnless(can_symlink(), "needs symbolic links")
    def test_a_checks_folder_that_links_to_the_project_is_read_as_before(self):
        os.rename(self.packs, self.packs + "-held")
        os.symlink(".", self.packs)
        write(self.folder, "model-gate.md", PACK)
        found, names = check_backlog.pack_findings(self.folder)
        self.assertEqual((found, names) == old_pack_findings(self.folder), True)
        self.assertIn("model-gate", names)

    def test_a_directory_named_like_a_pack_is_skipped(self):
        os.mkdir(os.path.join(self.packs, "dir.md"))
        code, out = self.check(self.folder)
        self.assertEqual(code, 1, out)
        self.assertIn("not read: checks/dir.md: not a regular file", out)
        self.assertIn("checks/dir.md: is a directory, not a pack file", out)

    def test_the_repos_fixtures_give_the_same_findings_as_before(self):
        folders = [self.folder, os.path.dirname(REAL_PACKS)]
        with tempfile.TemporaryDirectory() as empty:
            folders.append(empty)
        write(self.folder, "checks/notes.txt", "x")
        os.mkdir(os.path.join(self.packs, "sub"))
        write(self.folder, "checks/sub/inner.md", "x")
        broken = self.build(checks__model_gate_md=PACK.replace("## Verify\n- a\n", ""))
        folders.append(broken)
        differences = 0
        for each in folders:
            differences += check_backlog.pack_findings(each) != old_pack_findings(each)
        print(f"differences on {len(folders)} fixtures: {differences}", file=sys.stderr)
        self.assertEqual(differences, 0)


if __name__ == "__main__":
    unittest.main()
