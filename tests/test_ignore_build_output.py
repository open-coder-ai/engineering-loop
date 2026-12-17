"""ignore_build_output.py appends a language's missing build-output lines to .gitignore and never rewrites one."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

import helpers  # noqa: F401  (sets the suite's own HOME and git config)

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "engineering-loop", "scripts")
sys.path.insert(0, SCRIPTS)
import ignore_build_output as ignore


class IgnoreBuildOutput(unittest.TestCase):
    """The four cases: nothing there, already there, partly there, and a language that is not known."""

    def setUp(self):
        """Make an empty repo folder."""
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, ".gitignore")

    def run_script(self, *args):
        """Run main on the folder; return (exit code, what it printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ignore.main(["--repo", self.dir.name, *args])
        return code, out.getvalue().strip()

    def write(self, data):
        """Write the .gitignore bytes."""
        with open(self.path, "wb") as handle:
            handle.write(data)

    def read(self):
        """Return the .gitignore bytes, None when there is none."""
        try:
            with open(self.path, "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def test_an_empty_repo_gets_the_python_entries(self):
        self.assertEqual(self.run_script("--language", "python")[0], 0)
        self.assertEqual(self.read(), b"__pycache__/\n*.pyc\n")

    def test_a_python_repo_is_found_from_its_files(self):
        with open(os.path.join(self.dir.name, "pyproject.toml"), "w", encoding="utf-8") as handle:
            handle.write("[project]\n")
        code, said = self.run_script()
        self.assertEqual((code, self.read()), (0, b"__pycache__/\n*.pyc\n"))
        self.assertIn("__pycache__/", said)

    def test_a_gitignore_that_has_them_is_unchanged_byte_for_byte(self):
        for before in (b"__pycache__/\n*.pyc\n", b"# mine\r\n**/__pycache__\r\n*.pyc", b"**/__pycache__/\n*.pyc\nout/\n"):
            self.write(before)
            self.assertEqual(self.run_script("--language", "python"), (0, "nothing to add"))
            self.assertEqual(self.read(), before)

    def test_root_anchored_lines_do_not_stand_for_the_unanchored_ones(self):
        """C-O-12: `/__pycache__/` and `/*.pyc` cover the root only; a nested pkg/__pycache__/m.pyc stays visible."""
        self.write(b"/__pycache__/\n/*.pyc\n")
        self.assertEqual(self.run_script("--language", "python"), (0, "added to .gitignore: __pycache__/, *.pyc"))
        self.assertEqual(self.read(), b"/__pycache__/\n/*.pyc\n__pycache__/\n*.pyc\n")
        self.assertEqual(self.run_script("--language", "python"), (0, "nothing to add"))

    def test_a_gitignore_without_them_gets_only_the_missing_lines(self):
        self.write(b"build/\n*.pyc")
        self.run_script("--language", "python")
        self.assertEqual(self.read(), b"build/\n*.pyc\n__pycache__/\n")
        self.write(b"out/\r\n")
        self.run_script("--language", "python")
        self.assertEqual(self.read(), b"out/\r\n__pycache__/\r\n*.pyc\r\n")

    def test_a_negated_or_commented_line_is_not_an_entry(self):
        self.write(b"# __pycache__/\n!*.pyc\n")
        self.run_script("--language", "python")
        self.assertEqual(self.read(), b"# __pycache__/\n!*.pyc\n__pycache__/\n*.pyc\n")

    def test_an_unknown_language_or_none_found_writes_nothing(self):
        self.assertEqual(self.run_script(), (0, "nothing to add"))
        self.assertIsNone(self.read())
        with open(os.path.join(self.dir.name, "main.rs"), "w", encoding="utf-8") as handle:
            handle.write("fn main() {}\n")
        self.assertEqual(self.run_script(), (0, "nothing to add"))
        self.assertIsNone(self.read())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_script("--language", "cobol")[0], 2)
        self.assertIsNone(self.read())

    def test_no_pattern_is_a_session_verdict_file(self):
        with open(ignore.TABLE, encoding="utf-8") as handle:
            table = json.load(handle)["languages"]
        for entry in table.values():
            for pattern in entry["patterns"]:
                self.assertNotIn("verdict", pattern.lower())


if __name__ == "__main__":
    unittest.main()
