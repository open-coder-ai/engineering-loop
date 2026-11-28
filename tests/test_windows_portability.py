"""Tests that command values keep Windows paths, the printed driver command runs in PowerShell, and git output is UTF-8."""
import glob
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import loop_md  # noqa: E402

PYTHON = r"C:\Python314\python.exe"
SCRIPT_DIR = r"C:\Users\dev\.claude\plugins\cache\engineering-loop\engineering-loop\0.12.0\scripts"
DRY_RUN = SCRIPT_DIR + r"\dry_run.py"
MESSAGE = "Add the tally \u00b7 the \u201cwords\u201d count\n"


class SplitCommand(unittest.TestCase):
    """split_command keeps a Windows path whole on Windows and splits as POSIX shlex elsewhere."""

    def test_a_windows_path_survives_on_windows(self):
        """Backslashes stay in the words, where POSIX shlex would drop them."""
        words = loop_md.split_command(f"{PYTHON} {DRY_RUN} preflight __FOLDER__", windows=True)
        self.assertEqual(words, [PYTHON, DRY_RUN, "preflight", "__FOLDER__"])

    def test_quotes_around_a_windows_path_are_dropped(self):
        """A quoted path with a space is one word, without its quotes."""
        words = loop_md.split_command(r'"C:\Program Files\Python\python.exe" -c "print(1)"', windows=True)
        self.assertEqual(words, [r"C:\Program Files\Python\python.exe", "-c", "print(1)"])

    def test_posix_is_unchanged(self):
        """Off Windows the result is exactly shlex.split."""
        text = r"a 'b c' d\ e \x"
        self.assertEqual(loop_md.split_command(text, windows=False), ["a", "b c", "d e", "x"])
        with mock.patch.object(loop_md, "WINDOWS", False):
            self.assertEqual(loop_md.split_command(text), ["a", "b c", "d e", "x"])


class ShellCommand(unittest.TestCase):
    """shell_command prints one line that runs as printed in the shell the person uses."""

    def test_powershell_call_on_windows(self):
        """On Windows the line starts with & and quotes with single quotes, doubling an embedded one."""
        line = loop_md.shell_command([PYTHON, DRY_RUN, "--note", "a b", "it's"], windows=True)
        self.assertEqual(line, f"& {PYTHON} {DRY_RUN} --note 'a b' 'it''s'")

    def test_comma_and_at_are_quoted_for_powershell(self):
        """A word with , or @ is single-quoted, as PowerShell would read it as an array or a splat."""
        line = loop_md.shell_command([PYTHON, r"C:\a,b\x.py", r"C:\@x\y.py"], windows=True)
        self.assertEqual(line, f"& {PYTHON} 'C:\\a,b\\x.py' 'C:\\@x\\y.py'")

    def test_posix_quoting_is_unchanged(self):
        """Off Windows the line is the shlex.quote join."""
        self.assertEqual(loop_md.shell_command(["/usr/bin/python3", "a b", "it's"], windows=False),
                         "/usr/bin/python3 'a b' 'it'\"'\"'s'")

    def test_driver_notice_prints_a_powershell_command(self):
        """The driver command in the notice starts with &, and its --preflight value splits back into the paths."""
        case = {"name": "project-three-items", "branch": "project/tally"}
        with mock.patch.object(loop_md, "WINDOWS", True), mock.patch.object(sys, "executable", PYTHON), \
                mock.patch.object(dry_run, "HERE", SCRIPT_DIR):
            text = dry_run.driver_notice(case, {"folder": r"C:\sandbox\specs"}, r"C:\sandbox\prod")
        line = next(row.strip() for row in text.splitlines() if row.strip().startswith("& "))
        self.assertTrue(line.startswith(f"& {PYTHON} {os.path.join(SCRIPT_DIR, 'project_run.py')} start --repo C:\\sandbox\\prod "))
        value = line.split("--preflight ", 1)[1]
        self.assertTrue(value.startswith("'") and value.endswith("'"))
        self.assertEqual(loop_md.split_command(value[1:-1], windows=True),
                         [PYTHON, os.path.join(SCRIPT_DIR, "dry_run.py"), "preflight", "__FOLDER__"])

    def test_an_install_path_with_a_space_survives_the_preflight_value(self):
        """The --preflight value splits back into the same words on Windows and on POSIX."""
        case = {"name": "project-three-items", "branch": "project/tally"}
        for windows, python, here in ((True, r"C:\Program Files\Python314\python.exe", r"C:\Users\j j\scripts"),
                                      (False, "/opt/my python/bin/python3", "/home/j j/scripts")):
            with mock.patch.object(loop_md, "WINDOWS", windows), mock.patch.object(sys, "executable", python), \
                    mock.patch.object(dry_run, "HERE", here):
                text = dry_run.driver_notice(case, {"folder": "f"}, "prod")
            line = next(row.strip() for row in text.splitlines() if "--preflight" in row)
            value = line.split("--preflight ", 1)[1]
            value = value[1:-1].replace("''", "'") if windows else loop_md.split_command(value, False)[0]
            self.assertEqual(loop_md.split_command(value, windows),
                             [python, os.path.join(here, "dry_run.py"), "preflight", "__FOLDER__"])


class GitOutputIsUtf8(unittest.TestCase):
    """The scripts' git helpers read a UTF-8 commit message intact even when the locale code page is not UTF-8."""

    def test_commit_message_reads_back_intact(self):
        """In a child with an ASCII locale, each helper returns the message unchanged."""
        with tempfile.TemporaryDirectory() as folder:
            note = os.path.join(folder, "message.txt")
            with open(note, "w", encoding="utf-8", newline="") as handle:
                handle.write(MESSAGE)
            repo = os.path.join(folder, "repo")
            os.mkdir(repo)
            for args in (["init", "-q", "-b", "main"], ["-c", "user.name=T", "-c", "user.email=t@example.com",
                         "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "-F", note]):
                subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)
            code = (
                "import sys\nimport loop_md, project_run\n"
                "out = [loop_md.git(sys.argv[1], 'log', '-1', '-z', '--format=%B')[0],\n"
                "       project_run.run_git(sys.argv[1], 'log', '-1', '--format=%B')[1]]\n"
                "sys.stdout.buffer.write('\\x00'.join(out).encode('utf-8'))\n")
            env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0",
                   "PYTHONIOENCODING": "ascii"}
            done = subprocess.run([sys.executable, "-c", code, repo], cwd=SCRIPTS, env=env, capture_output=True,
                                  check=False)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
            first, second = done.stdout.decode("utf-8").split("\x00")
            self.assertEqual(first.strip(), MESSAGE.strip())
            self.assertEqual(second, MESSAGE.strip())


class ConsoleReplace(unittest.TestCase):
    """console_replace keeps a console that cannot encode a character from crashing a script that prints it."""

    def test_a_cp1252_stream_prints_a_question_mark_after_it_where_it_raised_before(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", write_through=True)
        with self.assertRaises(UnicodeEncodeError):
            stream.write("a \u2192 b")
        with mock.patch.object(sys, "stdout", stream), mock.patch.object(sys, "stderr", io.StringIO()):
            loop_md.console_replace()
            print("a \u2192 b")
        self.assertEqual(raw.getvalue(), b"a ? b\r\n" if os.name == "nt" else b"a ? b\n")

    def test_a_stream_that_cannot_be_reconfigured_is_left_alone(self):
        with mock.patch.object(sys, "stdout", io.StringIO()), mock.patch.object(sys, "stderr", io.StringIO()):
            loop_md.console_replace()

    def test_every_script_that_prints_calls_it_in_main(self):
        quiet = {"check_author.py", "scrub_content.py"}
        missing = []
        for path in sorted(glob.glob(os.path.join(SCRIPTS, "*.py"))):
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            entry = re.search(r"^def main\(argv=None\):.*?(?=^if __name__)", text, re.MULTILINE | re.DOTALL)
            if entry and os.path.basename(path) not in quiet and "\n    console_replace()\n" not in entry.group(0):
                missing.append(os.path.basename(path))
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
