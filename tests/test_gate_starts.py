"""How many processes the guard starts to judge one command of a lean run."""
import json
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, write
from test_lean_gate import LeanBase

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_starts_child.py")
COMMIT = "git commit -m x -- slug.py"


class Starts(LeanBase):
    """Each command is judged in a fresh process, as the hook is run."""

    def judge(self, command, cwd=None, **env):
        """Return (what the hook printed, the argv of each process it started)."""
        out = os.path.join(self.folder_(), "starts.json")
        done = subprocess.run([sys.executable, CHILD, out, cwd or self.repo, command], capture_output=True,
                              text=True, env={**os.environ, **env}, check=False, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(out, encoding="utf-8") as handle:
            return done.stdout.strip(), json.load(handle)

    def allowed_within(self, command, most):
        write(self.repo, "slug.py", "def slugify(text):\n    return text.strip()\n")
        said, started = self.judge(command)
        self.assertEqual(said, "", command)
        self.assertLessEqual(len(started), most, "\n".join(" ".join(argv) for argv in started))

    def test_a_command_that_is_no_git(self):
        self.allowed_within("ls", 5)

    def test_git_status(self):
        self.allowed_within("git status", 8)

    def test_a_commit_of_named_files(self):
        self.allowed_within(COMMIT, 35)


class Transports(unittest.TestCase):
    def test_reading_an_address_gets_no_transport(self):
        for argv in (["git", "remote", "get-url", "origin"], ["git", "-C", ".", "remote", "get-url", "--push", "o"]):
            self.assertEqual(loop_paths.git_transports(argv, None)["GIT_ALLOW_PROTOCOL"], "", argv)
        for argv in (["git", "remote", "update"], ["git", "-C", "remote", "remote", "show", "origin"]):
            self.assertTrue(loop_paths.git_transports(argv, None)["GIT_ALLOW_PROTOCOL"], argv)


if __name__ == "__main__":
    unittest.main()
