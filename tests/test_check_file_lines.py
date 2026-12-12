"""tools/check_file_lines.py: a new file over the limit and a listed file that grew are refused; the repo passes."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "check_file_lines.py")
NAME = "plugins/engineering-loop/scripts/demo.py"


def write(path, data):
    """Write bytes to path, making its folders."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def lines(count, ending=b"\n", last=True):
    """Return count lines of code, each ended by ending, except the last when last is False."""
    return ending.join([b"x = 1"] * count) + (ending if last else b"")


class Fixture(unittest.TestCase):
    """A temporary repository with the data folder, a limit of 250 and one script."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = holder.name
        self.data = os.path.join(self.root, "data")
        write(os.path.join(self.data, "limit.txt"), b"250\n")
        write(os.path.join(self.data, "scope.txt"), b"plugins/engineering-loop/scripts/*.py\ntools/*.py\n")

    def script(self, count, name=NAME, **kwargs):
        """Write a script of count lines."""
        write(os.path.join(self.root, name), lines(count, **kwargs))

    def listed(self, count, name=NAME):
        """List a file in the baseline at count."""
        write(os.path.join(self.data, "baseline", name + ".txt"), f"{count}\n".encode())

    def run_check(self):
        """Return (exit code, output) of the command on the fixture."""
        done = subprocess.run([sys.executable, SCRIPT, "--root", self.root, "--data", self.data],
                              capture_output=True, text=True, timeout=60, check=False)
        return done.returncode, done.stdout + done.stderr


class Refusals(Fixture):
    """The two wrong actions are refused; the right ones pass."""

    def test_a_file_of_250_lines_passes_and_one_of_251_is_refused(self):
        self.script(250)
        self.assertEqual(self.run_check()[0], 0)
        self.script(251, name="tools/new_tool.py")
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("REFUSED tools/new_tool.py: 251 lines", output)

    def test_a_listed_file_that_grew_by_one_line_is_refused(self):
        self.script(300)
        self.listed(300)
        self.assertEqual(self.run_check()[0], 0)
        self.script(301)
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn(f"REFUSED {NAME}: 301 lines, but the baseline lists 300", output)

    def test_a_listed_file_that_shrank_passes_and_says_to_lower_the_entry(self):
        self.script(299)
        self.listed(300)
        code, output = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("lower its baseline entry to 299", output)

    def test_a_listed_file_that_fits_the_limit_says_to_delete_the_entry(self):
        self.script(250)
        self.listed(300)
        code, output = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("delete its baseline entry", output)

    def test_an_entry_for_a_file_that_no_longer_exists_is_reported_not_kept_silently(self):
        self.listed(300)
        code, output = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn(f"note {NAME}: listed in the baseline (300) but not found; delete its baseline entry", output)

    def test_a_renamed_file_is_not_covered_by_the_old_entry(self):
        self.listed(300)
        self.script(300, name="plugins/engineering-loop/scripts/renamed.py")
        code, output = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("renamed.py: 300 lines", output)
        self.assertIn("demo.py: listed in the baseline (300) but not found", output)

    def test_a_file_outside_the_scope_is_not_counted(self):
        self.script(900, name="tests/test_big.py")
        self.assertEqual(self.run_check()[0], 0)


class Counting(Fixture):
    """How lines are counted: newlines, plus one for a last line with no newline; CRLF counts once."""

    def count(self, data):
        """Return the number the checker counts for data."""
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        try:
            import check_file_lines
        finally:
            sys.path.pop(0)
        path = os.path.join(self.root, "count.py")
        write(path, data)
        return check_file_lines.count_lines(path)

    def test_the_counting_rules(self):
        cases = [(b"", 0), (b"a", 1), (b"a\n", 1), (b"a\nb", 2), (b"a\nb\n", 2), (b"\n", 1), (b"a\r\nb\r\n", 2),
                 (b"a\r\nb", 2), (b"a\rb\n", 1)]
        for data, expected in cases:
            with self.subTest(data=data):
                self.assertEqual(self.count(data), expected)

    def test_the_limit_is_the_same_with_a_trailing_newline_without_one_and_with_crlf(self):
        for kwargs in ({}, {"last": False}, {"ending": b"\r\n"}, {"ending": b"\r\n", "last": False}):
            with self.subTest(kwargs=kwargs):
                self.script(250, **kwargs)
                self.assertEqual(self.run_check()[0], 0)
                self.script(251, **kwargs)
                self.assertEqual(self.run_check()[0], 1)


class Data(Fixture):
    """The limit is in data, and bad data is exit 2."""

    def test_the_limit_comes_from_the_data_file(self):
        self.script(120)
        write(os.path.join(self.data, "limit.txt"), b"100\n")
        self.assertEqual(self.run_check()[0], 1)

    def test_bad_data_is_exit_2(self):
        for name, data in (("limit.txt", b"many\n"), ("limit.txt", b"0\n"), ("scope.txt", b"\n"),
                           ("baseline/" + NAME + ".txt", b"-1\n"), ("baseline/" + NAME, b"5\n")):
            with self.subTest(name=name, data=data):
                self.setUp()
                write(os.path.join(self.data, name), data)
                self.assertEqual(self.run_check()[0], 2)

    def test_a_missing_data_folder_is_exit_2(self):
        self.data = os.path.join(self.root, "nowhere")
        self.assertEqual(self.run_check()[0], 2)


class Repo(unittest.TestCase):
    """The repository itself passes, and the checker is under the limit it enforces."""

    def test_the_repo_passes(self):
        done = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, timeout=60,
                              cwd=ROOT, check=False)
        self.assertEqual((done.returncode, done.stdout.count("REFUSED")), (0, 0), done.stdout)

    def test_the_limit_is_250(self):
        with open(os.path.join(ROOT, "tools", "file_lines", "limit.txt"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "250")
