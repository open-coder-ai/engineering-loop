"""build_packaging.py: git output is read as UTF-8 whatever the bytes, and a rebuild removes read-only files."""
import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)


def refuse_read_only(real):
    """Return an os.unlink that refuses a file without its write bit, as Windows does, and the paths it refused."""
    refused = []

    def unlink(path, *args, dir_fd=None, **kwargs):
        """Refuse a read-only file; remove anything else."""
        if not os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode & stat.S_IWUSR:
            refused.append(path)
            raise PermissionError(13, "Access is denied", str(path))
        return real(path, *args, dir_fd=dir_fd, **kwargs)

    return unlink, refused


class GitOutput(unittest.TestCase):
    """git() decodes its output as UTF-8 with replacement, never by the locale and never with a crash."""

    def test_bytes_that_are_not_utf8_come_back_replaced(self):
        with tempfile.TemporaryDirectory() as repo:
            with open(os.path.join(repo, "f"), "wb") as handle:
                handle.write(b"caf\xe9 \xff\n")
            for command in (["init", "-q"], ["add", "f"], ["-c", "user.name=t", "-c", "user.email=t@example.com",
                                                           "commit", "-q", "-m", "f"]):
                subprocess.run(["git", "-C", repo, *command], check=True, capture_output=True)
            self.assertEqual(packaging.git(repo, "show", "HEAD:f"), "caf� �\n")

    def test_the_git_call_names_its_encoding(self):
        with mock.patch.object(packaging.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "x", "")
            self.assertEqual(packaging.git(ROOT, "status"), "x")
        self.assertEqual((run.call_args.kwargs.get("encoding"), run.call_args.kwargs.get("errors")),
                         ("utf-8", "replace"))


class ReadOnlyRebuild(unittest.TestCase):
    """A rebuild into an earlier build removes its read-only files instead of failing on Windows."""

    def test_remove_tree_clears_the_read_only_bit_and_retries(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = os.path.join(folder, "tree")
            os.makedirs(os.path.join(tree, "sub"))
            locked = os.path.join(tree, "sub", "a.txt")
            with open(locked, "w", encoding="utf-8") as handle:
                handle.write("a")
            os.chmod(locked, stat.S_IRUSR)
            unlink, refused = refuse_read_only(os.unlink)
            with mock.patch("os.unlink", unlink):
                packaging.remove_tree(tree)
            self.assertEqual((len(refused), os.path.exists(tree)), (1, False))

    @unittest.skipIf(os.name == "nt", "shutil.rmtree opens no folder by descriptor on Windows: there is no open to refuse "
                                     "(a read-only file is the test above)")
    def test_a_folder_that_cannot_be_opened_is_opened_up_and_removed_not_a_type_error(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = os.path.join(folder, "tree")
            locked = os.path.join(tree, "sub", "deeper")
            os.makedirs(locked)
            with open(os.path.join(locked, "a.txt"), "w", encoding="utf-8") as handle:
                handle.write("a")
            os.chmod(locked, 0)
            os.chmod(os.path.dirname(locked), 0)
            real, refused = os.open, []

            def opener(path, flags, *args, dir_fd=None, **kwargs):
                """Refuse to open a folder without its read bit, as a user who cannot read it is refused."""
                mode = os.stat(path, dir_fd=dir_fd, follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode) and not mode & stat.S_IRUSR:
                    refused.append(path)
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, flags, *args, dir_fd=dir_fd, **kwargs)

            with mock.patch("os.open", opener):
                packaging.remove_tree(tree)
            self.assertEqual((len(refused) >= 2, os.path.exists(tree)), (True, False))

    @unittest.skipIf(os.name == "nt", "shutil.rmtree opens no folder by descriptor on Windows: there is no open to refuse "
                                     "(a read-only file is the test above)")
    def test_a_folder_that_stays_unreadable_is_an_error_not_a_loop(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = os.path.join(folder, "tree")
            os.makedirs(os.path.join(tree, "sub"))
            real = os.open

            def opener(path, flags, *args, dir_fd=None, **kwargs):
                """Refuse the sub folder whatever its mode."""
                if str(path).endswith("sub"):
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, flags, *args, dir_fd=dir_fd, **kwargs)

            with mock.patch("os.open", opener), self.assertRaises(PermissionError):
                packaging.remove_tree(tree)

    def test_a_rebuild_over_a_read_only_file_succeeds(self):
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "engineering-loop")
            self.assertEqual(packaging.build("goose", out), 0)
            locked = os.path.join(out, "skills", "run", "SKILL.md")
            os.chmod(locked, stat.S_IRUSR)
            unlink, refused = refuse_read_only(os.unlink)
            with mock.patch("os.unlink", unlink):
                self.assertEqual(packaging.build("goose", out), 0)
            self.assertTrue(refused)
            self.assertTrue(os.stat(locked).st_mode & stat.S_IWUSR)


class GeneratedFilesAreCurrent(unittest.TestCase):
    """Every generated file, the hash list included, is what the generator writes now."""

    def test_no_generated_file_is_stale_so_a_red_shard_shows_it_with_the_other_failures(self):
        stale = [path for path, text in packaging.expected().items()
                 if packaging.read(os.path.join(ROOT, path)) != text]
        self.assertEqual(stale, [], "run: python tools/build_packaging.py")

    def test_the_hash_list_names_each_file_by_its_generated_content_and_skips_itself(self):
        listed = dict(line.split("  ", 1)[::-1] for line in
                      packaging.expected()["plugins/engineering-loop/files.sha256"].splitlines())
        self.assertNotIn("files.sha256", listed)
        self.assertIn("scripts/headless.json", listed)
        self.assertIn(".claude-plugin/plugin.json", listed)

    def test_the_hash_tool_agrees_with_the_generator(self):
        done = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "plugin_hashes.py"), "--check"],
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_docs_do_not_state_a_plugin_version_that_the_manifest_can_outgrow(self):
        for name in ("README.md", "docs/overview.md", "SECURITY.md"):
            with self.subTest(name=name):
                self.assertNotRegex(packaging.read(os.path.join(ROOT, name)), r"(?i)\bversion \d+\.\d+\.\d+")


if __name__ == "__main__":
    unittest.main()
