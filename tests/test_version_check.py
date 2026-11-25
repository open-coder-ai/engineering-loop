"""Tests that a change under the plugin must come with a version bump."""
import importlib.util
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("build_packaging", os.path.join(ROOT, "tools", "build_packaging.py"))
packaging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packaging)
MANIFEST = '{"version": "1.0.0"}\n'


class VersionCheck(unittest.TestCase):
    """version_check against a throwaway repo whose main holds a plugin at 1.0.0."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)
        self.git("init", "-q", "-b", "main")
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", MANIFEST)
        self.write("plugins/engineering-loop/scripts/a.py", "a = 1\n")
        self.write("other.txt", "x\n")
        self.commit("base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("checkout", "-q", "-b", "work")

    def git(self, *args):
        """Run git in the throwaway repo."""
        subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)

    def write(self, path, text):
        """Write a file in the throwaway repo."""
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(text)

    def commit(self, message):
        """Commit everything."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def test_a_plugin_change_without_a_bump_fails_and_names_file_and_field(self):
        self.write("plugins/engineering-loop/scripts/a.py", "a = 2\n")
        self.commit("change")
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual(status, "fail")
        self.assertIn("plugins/engineering-loop/scripts/a.py", message)
        self.assertIn('"version" in plugins/engineering-loop/.claude-plugin/plugin.json', message)

    def test_a_plugin_change_with_a_bump_passes(self):
        self.write("plugins/engineering-loop/scripts/a.py", "a = 2\n")
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "1.0.1"}\n')
        self.commit("change")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_a_change_outside_the_plugin_passes(self):
        self.write("other.txt", "y\n")
        self.commit("change")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_main_against_itself_passes(self):
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_no_base_ref_skips(self):
        status, message = packaging.version_check(self.root, "origin/nowhere")
        self.assertEqual(status, "skip")
        self.assertIn("skipped", message)

    def test_an_explicit_missing_base_fails(self):
        status, message = packaging.version_check(self.root, "origin/nowhere", explicit=True)
        self.assertEqual(status, "fail")
        self.assertIn("failed", message)

    def test_a_version_that_goes_down_fails_and_names_both_versions(self):
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "0.9.0"}\n')
        self.commit("change")
        status, message = packaging.version_check(self.root, "origin/main")
        self.assertEqual(status, "fail")
        self.assertIn("has 1.0.0, found 0.9.0", message)

    def test_dotted_numbers_compare_as_numbers(self):
        self.write("plugins/engineering-loop/.claude-plugin/plugin.json", '{"version": "1.0.10"}\n')
        self.commit("change")
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "ok")

    def test_no_git_skips_by_default_and_fails_when_explicit(self):
        original = packaging.subprocess.run
        self.addCleanup(setattr, packaging.subprocess, "run", original)

        def broken(*args, **kwargs):
            raise FileNotFoundError("git")
        packaging.subprocess.run = broken
        self.assertEqual(packaging.version_check(self.root, "origin/main")[0], "skip")
        self.assertEqual(packaging.version_check(self.root, "origin/main", explicit=True)[0], "fail")


if __name__ == "__main__":
    unittest.main()
