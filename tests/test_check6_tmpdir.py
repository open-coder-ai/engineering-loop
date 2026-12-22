"""CHECK6-3: python started from a PATH folder reads the pyvenv.cfg beside it, under any TMPDIR, and the box stays shut.

python (site.py) stats `<folder>/pyvenv.cfg` and `<parent>/pyvenv.cfg` for the folder it was found in on PATH, then
opens the one that exists. Landlock does not stop the stat, so a file there the box did not grant ended python with
PermissionError. The box now grants those files alone, read-only; nothing around them.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import verify_box  # noqa: E402
import verify_box_sys  # noqa: E402
from verify_box_cfg import venv_configs  # noqa: E402

BOX = verify_box.available()[0]
CFG = "home = /usr/bin\ninclude-system-site-packages = false\n"


def read_it(path):
    """Return a python -c program that reads a file, so a refusal shows as PermissionError."""
    return f"open({path!r}).read()"


class Base(unittest.TestCase):
    """A scratch tree: a fake home, a checkout, a PATH folder holding a link to the real python under a TMPDIR."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="el-tmpdir-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home = os.path.join(self.top, "home")
        self.checkout = os.path.join(self.top, "checkout")
        os.makedirs(self.home)
        os.makedirs(self.checkout)

    def path_folder(self, tmpdir, name="bin-abc"):
        """Make tmpdir/name holding a link to python3, and return it."""
        folder = os.path.join(tmpdir, name)
        os.makedirs(folder, exist_ok=True)
        link = os.path.join(folder, "python3")
        if not os.path.lexists(link):
            os.symlink(os.path.realpath(sys.executable), link)
        return folder

    def boxed(self, tmpdir, folder, *command):
        """Run the command in the box with TMPDIR=tmpdir and PATH=folder:/usr/bin; return (code, output)."""
        env = {"HOME": self.home, "TMPDIR": tmpdir, "PATH": os.pathsep.join([folder, "/usr/bin", "/bin"]),
               "PYTHONNOUSERSITE": "1"}
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "verify_box.py"), "--checkout", self.checkout,
                               "--", *command], cwd=self.checkout, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120, check=False)
        return done.returncode, done.stdout + done.stderr

    def shut(self, tmpdir, folder, path):
        """Assert that a boxed python cannot read path."""
        code, said = self.boxed(tmpdir, folder, "python3", "-c", read_it(path))
        self.assertNotEqual(code, 0, f"{path} was readable: {said}")
        self.assertIn("PermissionError", said)


class Granting(Base):
    """venv_configs: which pyvenv.cfg files are granted, without a box."""

    def test_the_file_beside_a_path_folder_and_beside_its_parent_are_granted(self):
        folder = self.path_folder(os.path.join(self.top, "tmp"))
        write(os.path.dirname(folder), "pyvenv.cfg", CFG)
        write(folder, "pyvenv.cfg", CFG)
        found = venv_configs(self.home, [], folder, [], [])
        self.assertEqual(sorted(found), sorted([os.path.join(folder, "pyvenv.cfg"),
                                                os.path.join(os.path.dirname(folder), "pyvenv.cfg")]))

    def test_nothing_is_granted_for_a_relative_entry_or_a_missing_file(self):
        folder = self.path_folder(os.path.join(self.top, "tmp"))
        self.assertEqual(venv_configs(self.home, [], os.pathsep.join(["bin", ".", folder]), [], []), {})

    def test_a_link_or_a_big_file_or_a_directory_is_not_granted(self):
        folder = self.path_folder(os.path.join(self.top, "tmp"))
        secret = write(self.home, ".ssh/id_rsa", "key\n")
        os.symlink(secret, os.path.join(folder, "pyvenv.cfg"))
        write(os.path.dirname(folder), "pyvenv.cfg", "x" * 5000)
        self.assertEqual(venv_configs(self.home, [], folder, [], []), {})
        os.remove(os.path.join(folder, "pyvenv.cfg"))
        os.mkdir(os.path.join(folder, "pyvenv.cfg"))
        self.assertEqual(venv_configs(self.home, [], folder, [], []), {})

    def test_where_the_system_has_no_open_flags_for_links_a_file_is_granted_and_a_link_is_not(self):
        """Windows has no O_NONBLOCK, O_NOFOLLOW or O_CLOEXEC: the file still reads, and a link is refused by a check."""
        folder = self.path_folder(os.path.join(self.top, "tmp"))
        secret = write(self.home, ".ssh/id_rsa", "key\n")
        plain = write(os.path.dirname(folder), "pyvenv.cfg", CFG)
        os.symlink(secret, os.path.join(folder, "pyvenv.cfg"))
        gone = {name: getattr(os, name) for name in ("O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC") if hasattr(os, name)}
        for name in gone:
            delattr(os, name)
        try:
            found = venv_configs(self.home, [], folder, [], [])
        finally:
            for name, value in gone.items():
                setattr(os, name, value)
        self.assertEqual(sorted(found), [plain])

    def test_a_hard_link_to_a_file_is_not_granted(self):
        """A secret hard-linked as pyvenv.cfg has two names: nlink is 2, so it is refused, whatever it holds."""
        folder = self.path_folder(os.path.join(self.top, "tmp"))
        secret = write(self.home, ".local/real.cfg", CFG)
        os.link(secret, os.path.join(folder, "pyvenv.cfg"))
        self.assertEqual(venv_configs(self.home, [], folder, [], []), {})

    def test_a_file_that_does_not_read_as_a_pyvenv_cfg_is_not_granted(self):
        folder = self.path_folder(os.path.join(self.top, "tmp"))
        for text in ("-----BEGIN OPENSSH PRIVATE KEY-----\nabc=\n", "token = abc\n", "home = /usr\nnot a pair\n", "",
                     "HOME=/root\nGH_TOKEN=abc\n", "home = /usr\nGH_TOKEN = abc\n"):
            with self.subTest(text=text):
                write(folder, "pyvenv.cfg", text)
                self.assertEqual(venv_configs(self.home, [], folder, [], []), {})
        for text in ("# made by venv\nhome = /usr/bin\n\nversion = 3.12.1\n",
                     "home = /usr/bin\nimplementation = CPython\nversion_info = 3.12.1.final.0\nvirtualenv = 20.26\n"
                     "include-system-site-packages = false\nbase-prefix = /usr\nbase-exec-prefix = /usr\n"
                     "base-executable = /usr/bin/python3.12\n",
                     "home = /usr/bin\ninclude-system-site-packages = false\nversion = 3.13.0\nexecutable = /usr/bin/p\n"
                     "command = /usr/bin/python3 -m venv /x\nprompt = x\n"):
            with self.subTest(correct=text[:30]):
                write(folder, "pyvenv.cfg", text)
                self.assertEqual(len(venv_configs(self.home, [], folder, [], [])), 1)

    def test_a_listed_secret_is_not_granted_whatever_its_name(self):
        secrets = [os.path.join(self.home, "vault")]
        folder = self.path_folder(os.path.join(self.home, "vault", "tmp"))
        write(folder, "pyvenv.cfg", CFG)
        self.assertEqual(venv_configs(self.home, secrets, folder, [], []), {})


@unittest.skipUnless(BOX, "the verify box is not available here")
class Swapped(Base):
    """A file swapped in after the look is refused when the rule is made (the box would not start)."""

    def rule(self, path, ident):
        """Make the rule for path pinned to ident; restrict raises before it enforces anything."""
        verify_box_sys.restrict([(path, verify_box_sys.READ_FILE)], 7, stop_tcp=False, pinned={path: ident})

    def setUp(self):
        super().setUp()
        self.path = write(self.top, "pyvenv.cfg", CFG)
        info = os.stat(self.path)
        self.ident = (info.st_dev, info.st_ino)

    def test_a_link_swapped_in_for_the_file_is_refused(self):
        secret = write(self.home, ".ssh/id_ed25519", "key\n")
        os.remove(self.path)
        os.symlink(secret, self.path)
        with self.assertRaises(OSError):
            self.rule(self.path, self.ident)

    def test_another_file_or_a_second_name_swapped_in_is_refused(self):
        other = write(self.top, "other.cfg", CFG)
        os.replace(other, self.path)
        with self.assertRaises(OSError):
            self.rule(self.path, self.ident)
        os.link(self.path, os.path.join(self.top, "second name"))
        info = os.stat(self.path)
        with self.assertRaises(OSError):
            self.rule(self.path, (info.st_dev, info.st_ino))


@unittest.skipUnless(BOX, "the verify box is not available here")
class InTheBox(Base):
    """python from a PATH folder under a TMPDIR starts in the box, and the home folder and secrets stay unreadable."""

    def holds(self, tmpdir):
        """Run the cases for a TMPDIR: python starts with the file beside the folder, or beside its parent, or both."""
        folder = self.path_folder(tmpdir)
        code, said = self.boxed(tmpdir, folder, "python3", "-c", "pass")
        self.assertEqual(code, 0, f"no pyvenv.cfg, python does not start: {said}")
        for where in (os.path.dirname(folder), folder):
            with self.subTest(file=os.path.join(where, "pyvenv.cfg")):
                path = write(where, "pyvenv.cfg", CFG)
                code, said = self.boxed(tmpdir, folder, "python3", "-c", "pass")
                self.assertEqual(code, 0, said)
                os.remove(path)
        write(os.path.dirname(folder), "pyvenv.cfg", CFG)
        write(folder, "pyvenv.cfg", CFG)
        code, said = self.boxed(tmpdir, folder, "python3", "-c", "pass")
        self.assertEqual(code, 0, said)
        self.stays_shut(tmpdir, folder)

    def stays_shut(self, tmpdir, folder):
        """The home folder, a secret, a sibling of the granted file and another pyvenv.cfg stay unreadable."""
        notes = write(self.home, "notes.txt", "private\n")
        key = write(self.home, ".ssh/id_rsa", "key\n")
        sibling = write(os.path.dirname(folder), "sibling.txt", "next to the granted file\n")
        other = write(os.path.dirname(folder), "elsewhere/pyvenv.cfg", CFG)
        for path in (notes, key, sibling, other):
            with self.subTest(unreadable=path):
                self.shut(tmpdir, folder, path)
        code, said = self.boxed(tmpdir, folder, "python3", "-c", f"import os; os.listdir({self.home!r})")
        self.assertNotEqual(code, 0, f"the home folder could be listed: {said}")

    def test_a_custom_tmpdir(self):
        tmpdir = os.path.join(self.top, "custom tmp")
        os.makedirs(tmpdir)
        self.holds(tmpdir)

    def test_a_tmpdir_shaped_like_the_default_of_macos(self):
        """/var/folders/xx/<hash>/T: deep, with a parent the box does not grant (macOS itself has no box: unmeasured)."""
        tmpdir = os.path.join(self.top, "var", "folders", "zz", "x4_k9q2n5w1", "T")
        os.makedirs(tmpdir)
        self.holds(tmpdir)

    def test_a_tmpdir_inside_the_home_folder(self):
        tmpdir = os.path.join(self.home, "scratch")
        os.makedirs(tmpdir)
        self.holds(tmpdir)

    def test_a_pyvenv_cfg_in_the_home_folder_beside_a_path_folder_is_not_the_home_folder(self):
        folder = self.path_folder(self.home, "bin")
        write(self.home, "pyvenv.cfg", CFG)
        notes = write(self.home, "notes.txt", "private\n")
        code, said = self.boxed(self.top, folder, "python3", "-c", "pass")
        self.assertEqual(code, 0, said)
        self.shut(self.top, folder, notes)


if __name__ == "__main__":
    unittest.main()
