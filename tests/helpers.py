"""Shared helpers for the script tests: run a script, build a spec folder, build a git repo."""
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop", "scripts")


def run_script(name, *args, cwd=None):
    """Run a script as the orchestrator agent would and return (exit code, stdout, stderr)."""
    result = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, name), *args], capture_output=True, text=True, cwd=cwd, check=False
    )
    return result.returncode, result.stdout, result.stderr


def write(root, name, text):
    """Write a file under root, creating its folders."""
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


class RepoCase(unittest.TestCase):
    """A test case with a temporary git repository in self.repo."""

    def setUp(self):
        """Create the repository with one commit."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = folder.name
        self.git("init", "-q", "-b", "main")
        write(self.repo, "README.md", "start\n")
        self.base = self.commit("start")

    def git(self, *args):
        """Run git in the repository and return its output."""
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
        result = subprocess.run(["git", "-C", self.repo, *identity, *args], capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def commit(self, message):
        """Commit everything and return the commit hash."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")
