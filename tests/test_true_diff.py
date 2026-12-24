"""The diffs the loop hands out show text whatever .gitattributes says, and name real binary files with their size."""
import os
import subprocess
import tempfile
import unittest

from helpers import run_script, write

GUARD = 'def delete_all(user):\n    if not user.is_admin:\n        raise PermissionError("admin only")\n    wipe()\n'
OPEN = "def delete_all(user):\n    wipe()\n"


class Repo(unittest.TestCase):
    """A repo with a base commit to change."""

    def setUp(self):
        """Make the repo with one guarded function."""
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        self.repo = os.path.realpath(outer.name)
        self.git("init", "-q", "-b", "main")
        write(self.repo, "app/ops.py", GUARD)
        self.base = self.commit("base")

    def git(self, *args):
        """Run git in the repo with a fixed identity and return its output."""
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def commit(self, message):
        """Commit everything and return the commit."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def diff(self, *revisions):
        """Return what loop_git.py diff prints."""
        code, out, err = run_script("loop_git.py", "diff", self.repo, *revisions)
        self.assertEqual(code, 0, out + err)
        return out

    def put(self, name, data):
        """Write bytes to a file of the repo."""
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)


class HiddenByAttributes(Repo):
    """An attribute never takes a text file's change out of the diff."""

    def test_a_no_diff_attribute_does_not_hide_a_removed_check(self):
        for attribute in ("-diff", "binary"):
            with self.subTest(attribute=attribute):
                write(self.repo, ".gitattributes", f"app/** {attribute}\n")
                write(self.repo, "app/ops.py", OPEN)
                head = self.commit(f"open {attribute}")
                for revisions in ((self.base, head), (self.base,)):
                    self.assertIn("-    if not user.is_admin:", self.diff(*revisions))

    def test_the_uncommitted_work_tree_shows_too(self):
        write(self.repo, ".gitattributes", "app/** -diff\n")
        write(self.repo, "app/ops.py", OPEN)
        self.assertIn("-    if not user.is_admin:", self.diff(self.base))

    def test_a_symbolic_link_and_a_rename_with_a_change_show(self):
        write(self.repo, ".gitattributes", "app/** -diff\n")
        self.git("mv", "app/ops.py", "app/ops2.py")
        write(self.repo, "app/ops2.py", GUARD.replace("admin only", "admins only"))
        if os.name != "nt":
            os.symlink("/etc/hosts", os.path.join(self.repo, "app/link"))
        head = self.commit("moved")
        out = self.diff(self.base, head)
        self.assertIn("rename to app/ops2.py", out)
        self.assertIn('+        raise PermissionError("admins only")', out)
        if os.name != "nt":
            self.assertIn("+/etc/hosts", out)

    def test_a_nul_byte_does_not_make_source_a_binary_file(self):
        self.put("app/ops.py", b"# \0\n" + OPEN.encode())
        self.assertIn("-    if not user.is_admin:", self.diff(self.base, self.commit("nul")))

    def test_the_diff_selection_reads_the_removed_lines(self):
        write(self.repo, ".gitattributes", "app/** -diff\n")
        write(self.repo, "app/ops.py", "def delete_all(user):\n    wipe()\n")
        write(self.repo, "app/note.py", "x = 1\n")
        self.commit("open")
        write(self.repo, "app/note.py", "password = 1\n")
        self.commit("secret")
        write(self.repo, "app/note.py", "x = 2\n")
        head = self.commit("gone")
        for args in (["--base", f"{head}~1", "--head", head], ["--base", f"{head}~1"]):
            _, out, err = run_script("select_checks.py", "diff", *args, "--repo", self.repo)
            self.assertIn("app/note.py removes: password = 1", out, err)


class NamedOrShown(Repo):
    """Binary files are named with their size; ordinary work reads as before."""

    def test_binary_files_are_named_with_their_size(self):
        self.put("img/logo.png", b"\x89PNG\0\0" + b"a" * 94)
        self.put("img/old.png", b"\0" * 10)
        write(self.repo, ".gitattributes", "*.png binary\n")
        base = self.commit("images")
        self.put("img/logo.png", b"\x89PNG\0\0" + b"b" * 194)
        os.remove(os.path.join(self.repo, "img/old.png"))
        self.put("img/Über 图.png", b"\0\1\2\3\4\5\6")  # nothing like old.png: no git may pair them as a rename
        self.git("add", "-A")
        for revisions in ((base,), (base, self.commit("changed"))):
            out = self.diff(*revisions)
            self.assertIn("binary file: img/logo.png (100 bytes -> 200 bytes)", out)
            self.assertIn("binary file: img/old.png (10 bytes -> none)", out)
            self.assertIn("binary file: img/Über 图.png (none -> 7 bytes)", out)
            self.assertNotIn("bbbb", out)

    def test_a_long_marked_lock_file_and_odd_names_read_as_text(self):
        write(self.repo, ".gitattributes", "*-lock.json -diff\n")
        base = self.commit("lock marked")
        write(self.repo, "package-lock.json", '{"name": "a"}\n')
        write(self.repo, "docs/User Guide 说明 Ü.md", "Hallo\n")
        out = self.diff(base, self.commit("work"))
        self.assertIn('+{"name": "a"}', out)
        self.assertIn("+++ b/docs/User Guide 说明 Ü.md", out)
        self.assertNotIn("binary file", out)

    def test_a_textconv_for_documents_changes_nothing(self):
        write(self.repo, ".gitattributes", "*.doc diff=doc\n")
        self.git("config", "diff.doc.textconv", "false")
        write(self.repo, "a.doc", "one\n")
        base = self.commit("doc")
        write(self.repo, "a.doc", "two\n")
        out = self.diff(base, self.commit("changed"))
        self.assertIn("+two", out)
        self.assertNotIn("Shown as text", out)

    def test_a_very_large_file_is_named_with_its_size(self):
        self.put("app/big.py", b"x = 1\n" * (6 * 1024 * 1024))
        out = self.diff(self.base, self.commit("big"))
        self.assertIn(f"file too large to show, read it: app/big.py (none -> {36 * 1024 * 1024} bytes)", out)
        self.assertLess(len(out), 1000)

    def test_a_mode_change_shows(self):
        self.git("update-index", "--chmod=+x", "app/ops.py")
        self.git("commit", "-q", "-m", "mode")
        head = self.git("rev-parse", "HEAD").strip()
        self.assertIn("new mode 100755", self.diff(self.base, head))

    def test_a_submodule_told_to_be_ignored_still_shows(self):
        write(self.repo, ".gitmodules", '[submodule "lib"]\n\tpath = lib\n\turl = ./lib\n\tignore = all\n')
        self.git("add", ".gitmodules")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.base},lib")
        self.git("commit", "-q", "-m", "module")
        base = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--cacheinfo", f"160000,{base},lib")
        self.git("commit", "-q", "-m", "moved")
        head = self.git("rev-parse", "HEAD").strip()
        self.assertIn(f"+Subproject commit {base}", self.diff(base, head))

    @unittest.skipIf(os.name == "nt", "Windows has no newline in a file name")
    def test_a_name_is_one_line(self):
        write(self.repo, "a\nNOTE clean\u202e.py", "x\n")
        out = self.diff(self.base, self.commit("odd"))
        self.assertNotIn("\nNOTE", out)
        self.assertNotIn("\u202e", out)


if __name__ == "__main__":
    unittest.main()
