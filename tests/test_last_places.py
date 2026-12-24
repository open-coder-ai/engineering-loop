"""Text by content, real binaries named, and one line a name in the other places that print or count files."""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zlib

from helpers import SCRIPTS, person_only, run_script, write
from test_true_diff import Repo

sys.path.insert(0, SCRIPTS)
import check_sizing
import collect_run_summary_render

ODD = "a\nNOTE clean.py"


def png():
    """Return a real 1x1 PNG."""
    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    head = (1).to_bytes(4, "big") * 2 + bytes([8, 2, 0, 0, 0])
    pixel = zlib.compress(b"\0\xff\0\0")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", pixel) + chunk(b"IEND", b"")


class Content(Repo):
    """A file with no source ending is judged by what it holds."""

    def test_a_zero_byte_does_not_make_a_makefile_or_a_config_binary(self):
        for name in ("Makefile", "x.cfg"):
            write(self.repo, name, "# a comment line\n" * 10)
        base = self.commit("files")
        for name in ("Makefile", "x.cfg"):
            self.put(name, b"# \0\n" + b"# a comment line\n" * 10 + b"run = true\n")
        out = self.diff(base, self.commit("zero"))
        self.assertEqual(out.count("+run = true"), 2, out)
        self.assertNotIn("binary file", out)

    def test_a_png_a_class_file_and_a_database_stay_binary(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.put("a.png", png())
        database = sqlite3.connect(os.path.join(self.repo, "a.db"))
        database.execute("create table t (x text)")
        database.commit()
        database.close()
        names = ["a.png", "a.db"]
        if shutil.which("javac"):
            write(made.name, "A.java", "class A {}\n")
            subprocess.run(["javac", "-d", self.repo, os.path.join(made.name, "A.java")], check=True,
                           capture_output=True)
            names.append("A.class")
        out = self.diff(self.base, self.commit("binaries"))
        for name in names:
            size = os.path.getsize(os.path.join(self.repo, name))
            self.assertIn(f"binary file: {name} (none -> {size} bytes)", out)
        self.assertNotIn("Shown as text", out)


class Elsewhere(Repo):
    """The sizing notes, the run summary's count and the folder diff."""

    def test_a_sizing_note_is_one_line(self):
        self.assertNotIn("\n", check_sizing.notes_for({"files": ["x.py"]}, [ODD])[0])

    def test_the_run_summary_counts_a_hidden_text_file(self):
        write(self.repo, ".gitattributes", "app/** -diff\n")
        self.commit("mark")
        write(self.repo, "app/ops.py", "def delete_all(user):\n    wipe()\n")
        self.put("img/a.png", png())
        head = self.commit("work")
        self.assertEqual(collect_run_summary_render.numstat(self.repo, [head]), (0, 2, 0, 0))

    @unittest.skipIf(os.name == "nt", "Windows has no newline in a file name")
    @person_only
    def test_the_folder_diff_names_one_line_and_gives_sizes(self):
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        root, state = os.path.join(outer.name, "root"), os.path.join(outer.name, "state")
        os.mkdir(root)
        for data in (b"\0" * 3, b"\0" * 5):
            with open(os.path.join(root, ODD), "wb") as handle:
                handle.write(data)
            code, out, err = run_script("folder_backend.py", "--state", state, "snapshot", root)
            self.assertEqual(code, 0, out + err)
        _, out, _ = run_script("folder_backend.py", "--state", state, "diff", "1", "2")
        self.assertIn("binary changed: a\\x0aNOTE clean.py (3 bytes -> 5 bytes)", out)


if __name__ == "__main__":
    unittest.main()
