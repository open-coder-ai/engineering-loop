"""The plugin's pre-tool hook command with no python on PATH: which branches it refuses on, and that it never
changes a verdict when python is there. The command text is read from hooks/claude-hooks.json and run in /bin/sh."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

HOOKS_JSON = os.path.join(os.path.dirname(SCRIPTS), "hooks", "claude-hooks.json")
PAYLOAD = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "git push origin main"}}
POSIX_ONLY = unittest.skipIf(os.name == "nt", "the hook command is for a POSIX shell")


def hook_text(path=HOOKS_JSON):
    """Return the shell command the hook file at path runs before a tool call."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]


def git(repo, *args):
    """Run git in repo and return its output."""
    done = subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          capture_output=True, text=True, check=True)
    return done.stdout


def make_repo(folder):
    """Create a git repo with one commit on main in a new folder under folder and return its path."""
    repo = tempfile.mkdtemp(dir=folder)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "first")
    return repo


def run_hook(text, repo, interpreters, folder):
    """Run the hook command text in sh with PATH holding only git and these interpreters; return (exit, out, err).

    interpreters maps a name to None (this test's own python) or to the text of a stub script.
    """
    bin_folder = tempfile.mkdtemp(dir=folder)
    os.symlink(shutil.which("git"), os.path.join(bin_folder, "git"))
    for name, stub in interpreters.items():
        if stub is None:
            os.symlink(sys.executable, os.path.join(bin_folder, name))
        else:
            path = os.path.join(bin_folder, name)
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(stub)
            os.chmod(path, 0o755)
    env = {"PATH": bin_folder, "HOME": folder, "CLAUDE_PROJECT_DIR": repo,
           "CLAUDE_PLUGIN_ROOT": os.path.dirname(SCRIPTS)}
    done = subprocess.run(["/bin/sh", "-c", text], input=json.dumps({**PAYLOAD, "cwd": repo}), env=env, cwd=repo,
                          capture_output=True, text=True, check=False)
    return done.returncode, done.stdout, done.stderr


def gate_stub(code):
    """Return a python stand-in that passes the `-c ""` probe and then stops the gate with this exit code."""
    return f'#!/bin/sh\ncase "$1" in -c) exit 0;; esac\nexit {code}\n'


def py_launcher_stub(code):
    """Return a Windows-style `py` stand-in: it needs -3 first, passes the `-c ""` probe, then exits with code."""
    return f'#!/bin/sh\n[ "$1" = -3 ] || exit 9\nshift\ncase "$1" in -c) exit 0;; esac\nexit {code}\n'


class NoPythonBranches(unittest.TestCase):
    """With no python on PATH the hook refuses on a loop branch and lets every branch that is not loop/* through."""

    LOOP = ("loop/001-x", "loop/csv-export")
    OTHER = ("main", "feature/x", "projects/x", "xproject/y", "project", "loops/x", "feature/project/x")

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.text = hook_text()

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def on(self, branch, interpreters=None):
        """In a fresh repo, check out branch (or detach for None) and run the hook with these interpreters."""
        repo = make_repo(self.folder.name)
        if branch != "main":
            git(repo, "checkout", "-q", *(["--detach"] if branch is None else ["-b", branch]))
        return run_hook(self.text, repo, interpreters or {}, self.folder.name)

    @POSIX_ONLY
    def test_a_loop_branch_is_refused_with_the_reason(self):
        for branch in self.LOOP:
            code, out, err = self.on(branch)
            self.assertEqual((code, out), (2, ""), (branch, err))
            self.assertIn("No python is on PATH", err, branch)

    @POSIX_ONLY
    def test_main_and_every_other_branch_is_let_through(self):
        for branch in self.OTHER + (None,):
            self.assertEqual(self.on(branch), (0, "", ""), branch)

    @POSIX_ONLY
    def test_a_gate_that_allows_leaves_the_exit_at_zero_on_every_branch(self):
        for branch in self.LOOP + ("project/demo", "main"):
            for interpreters in ({"python3": gate_stub(0)}, {"python": gate_stub(0)}, {"python3": None}):
                code, out = self.on(branch, interpreters)[:2]
                if interpreters == {"python3": None} and branch not in ("main", "project/demo"):  # the real gate: no link for this repo
                    self.assertEqual(code, 0)
                    self.assertIn("no link record", out, branch)
                else:
                    self.assertEqual((code, out), (0, ""), (branch, list(interpreters)))

    @POSIX_ONLY
    def test_a_gate_that_stops_refuses_on_every_branch(self):
        for branch in self.LOOP + ("project/demo", "main"):
            code, out, err = self.on(branch, {"python3": gate_stub(1)})
            self.assertEqual((code, out), (2, ""), (branch, err))
            self.assertIn("stopped with exit 1", err, branch)

    @POSIX_ONLY
    def test_only_the_py_launcher_runs_the_gate_with_minus_3(self):
        for branch in self.LOOP + ("main",):
            self.assertEqual(self.on(branch, {"py": py_launcher_stub(0)})[:2], (0, ""), branch)
            code, out, err = self.on(branch, {"py": py_launcher_stub(1)})
            self.assertEqual((code, out), (2, ""), (branch, err))
            self.assertIn("stopped with exit 1", err, branch)


if __name__ == "__main__":
    unittest.main()
