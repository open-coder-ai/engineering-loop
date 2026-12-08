"""Tests for pr_text_check.py: a pull-request body is checked for secret shapes and home-folder paths."""
import contextlib
import io
import os
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import pr_text_check  # noqa: E402
from guard_checks import secrets  # noqa: E402
from loop_md import MAX_BYTES  # noqa: E402

SCRIPT = "pr_text_check.py"
SECRET = "secrets/credential-pattern"
HOME = "local/home-folder-path"


def token():
    """Return a made-up GitHub-token-shaped value, built at run time so no secret shape is in the source."""
    return "gh" + "p_" + "Ab1" * 12


def cloud_key():
    """Return a made-up cloud-key-shaped value, built at run time."""
    return "AK" + "IA" + "Q" * 16


class PrTextCheck(unittest.TestCase):
    """The script against body files in a temporary folder."""

    def setUp(self):
        """Make a folder for the body files."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def check(self, text, name="body.md"):
        """Write a body file and return the script's (exit code, stdout, stderr) on it."""
        return run_script(SCRIPT, write(self.folder.name, name, text))

    def test_a_secret_shaped_value_is_named_by_line_and_rule_never_by_its_text(self):
        value = token()
        code, out, _ = self.check(f"## Summary\n\nFixed the login.\nThe token is {value} for now.\n")
        self.assertEqual(code, 1)
        self.assertIn(f"line 4: {SECRET}", out)
        self.assertNotIn(value, out)
        self.assertNotIn(value[4:12], out)

    def test_a_value_too_short_for_the_shape_passes(self):
        code, out, _ = self.check(f"## Summary\n\nThe token is {token()[:20]} for now.\n")
        self.assertEqual((code, out.strip()), (0, "no secret-shaped value or home-folder path found"))

    def test_a_home_folder_path_is_named_and_its_user_name_never_printed(self):
        for path in ("/home/alice/work/app/main.py", "/Users/alice/work/app", "C:\\Users\\alice\\work",
                     "C:/Users/alice/work", "/c/Users/alice/work", "/root/.config/app", "C:\\\\Users\\\\alice\\\\x"):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Ran the tests.\nThe log is at `{path}`.\n")
                self.assertEqual(code, 1)
                self.assertIn(f"line 2: {HOME}", out)
                self.assertNotIn("alice", out)
                self.assertNotIn(".config", out)

    def test_a_near_identical_path_that_names_no_home_folder_passes(self):
        for path in ("~/work/app/main.py", "/usr/home/alice/x", "https://example.org/home/alice/x",
                     "fx/home/hook-seen.json", "/home/<you>/work", "/Users/$USER/work", "C:\\Users\\...\\x",
                     "/c/Users/<u>/Work", "D:\\work\\spec", "/homepage/alice", "/root", "/root/", "/rooted/x",
                     "/home/", "/var/home2/alice"):
            with self.subTest(path=path):
                code, out, _ = self.check(f"Ran the tests.\nThe log is at `{path}`.\n")
                self.assertEqual((code, out.strip()), (0, "no secret-shaped value or home-folder path found"))

    def test_every_hit_is_listed_in_line_order_with_both_rules_on_one_line(self):
        lines = ["intro"] * 600
        lines[0] = f"key {cloud_key()}"
        lines[299] = f"/home/alice/x and {token()}"
        lines[599] = "/Users/bob/notes"
        code, out, _ = self.check("\n".join(lines) + "\n")
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"line 1: {SECRET}", f"line 300: {HOME}", f"line 300: {SECRET}",
                                            f"line 600: {HOME}", "4 hit(s)"])

    def test_crlf_and_cr_endings_keep_the_line_numbers(self):
        for ending in ("\r\n", "\r"):
            with self.subTest(ending=repr(ending)):
                code, out, _ = self.check(ending.join(["a", "b", "/home/alice/x", "c"]))
                self.assertEqual((code, out.splitlines()[0]), (1, f"line 3: {HOME}"))

    def test_the_secret_shapes_are_the_guards_list_and_scanner(self):
        self.assertIs(pr_text_check.secret_lines, secrets.secret_lines)
        with open(os.path.join(SCRIPTS, SCRIPT), encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("re.compile(", source)  # no copy of a pattern: both come from the guardrails data folder
        self.assertEqual(pr_text_check.compiled(pr_text_check.HOME_FILE).pattern,
                         pr_text_check.data(pr_text_check.HOME_FILE)["pattern"])
        self.assertEqual(pr_text_check.data(pr_text_check.HOME_FILE)["rule"], HOME)
        self.assertNotIn("open(", source)
        code, out, _ = self.check(f"The key is {cloud_key()}.\n")
        self.assertEqual((code, out.splitlines()[0]), (1, f"line 1: {SECRET}"))

    def test_a_file_over_the_size_cap_is_not_checked(self):
        code, out, err = self.check("a" * (MAX_BYTES + 1))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot check", err)
        self.assertIn("over 2 MB", err)

    def test_a_missing_file_a_directory_and_bytes_that_are_not_utf8_cannot_be_checked(self):
        bad = os.path.join(self.folder.name, "bad.md")
        with open(bad, "wb") as handle:
            handle.write(b"ok\n\xff\xfe /home/alice/x\n")
        for path in (os.path.join(self.folder.name, "missing.md"), self.folder.name, bad):
            with self.subTest(path=os.path.basename(path)):
                code, out, err = run_script(SCRIPT, path)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("error:", err)

    def test_a_scan_past_its_deadline_stops_as_cannot_check(self):
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()) as err:
            pr_text_check.hits("a\n" * 10, time.monotonic() - 1)
        self.assertIn("cannot check", err.getvalue())
        self.assertEqual(stopped.exception.code, 2)

    def test_hostile_input_at_the_size_cap_ends_inside_the_time_limit(self):
        seed = "api_" + "key="
        code, out, err = self.check((seed * (MAX_BYTES // len(seed)))[:MAX_BYTES - 1])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("no secret-shaped value", out)


if __name__ == "__main__":
    unittest.main()
