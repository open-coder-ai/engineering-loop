"""Shared by the guard scan tests: made-up values (assembled at run time), file builders and the pack index."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import guard_scan  # noqa: E402
from guard_scan import ChangedFile  # noqa: E402

INDEX = guard_scan.load_index(guard_scan.INDEX)
ALL = ",".join(INDEX)

# Made-up values are assembled at run time, so no file here holds a token-shaped string.
AWS = "AKIA" + "IOSFODNN7" + "EXAMPLE"
GITHUB = "gh" + "p_" + "a1B2c3D4" * 4 + "a1B2"
TEST_URL = '"https://X-Access-Token:abc@GitHub.com/O/R.git/"'
BIDI = "\u202e"
ZERO_WIDTH = "\u200b"


def added(path, text):
    """Return a file the change adds."""
    return ChangedFile(path, None, text, "added")


def edited(path, old, new):
    """Return a file the change edits."""
    return ChangedFile(path, old, new, "modified")


def hits(check, *files):
    """Return the lines of (file, line) one check reports on the added-new view of the files."""
    change = list(files)
    return [(item.file, item.line) for item in guard_scan.added_findings(
        guard_scan.REGISTRY[check], change, guard_scan.baseline(change))]


class GitCase(unittest.TestCase):
    """A temporary git repository with helpers to commit files and run guard_scan.py scan over a range."""

    def setUp(self):
        """Make a repository with one commit that holds an ordinary file."""
        self.repo = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.repo, ignore_errors=True))
        self.git("init", "-q")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "commit.gpgsign", "false")
        self.commit({"README.txt": "hello\n"}, "first")

    def git(self, *args):
        """Run git in the repository and return its stdout."""
        done = subprocess.run(["git", "-C", self.repo, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=True)
        return done.stdout.strip()

    def commit(self, files, message="c", remove=(), rename=()):
        """Write files (a str is text, bytes is binary), remove or rename some, commit, and return the new sha."""
        for old, new in rename:
            os.makedirs(os.path.dirname(os.path.join(self.repo, *new.split("/"))) or self.repo, exist_ok=True)
            self.git("mv", old, new)
        for name in remove:
            self.git("rm", "-q", name)
        for name, content in files.items():
            path = os.path.join(self.repo, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(content if isinstance(content, bytes) else content.encode("utf-8"))
            self.git("add", "--", name)
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def scan(self, base, head, *extra, packs=ALL):
        """Run `scan` over base..head and return (code, stdout, stderr)."""
        return run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", base, "--head", head, "--packs", packs,
                          *extra)

    def blob_commit(self, files, message="c"):
        """Commit files given as {path: bytes} straight into the index, so any name works whatever the file system."""
        for name, content in files.items():
            sha = subprocess.run(["git", "-C", self.repo, "hash-object", "-w", "--stdin"], input=content,
                                 capture_output=True, check=True).stdout.decode().strip()
            subprocess.run(["git", "-C", self.repo, "update-index", "--add", "--cacheinfo",
                            f"100644,{sha},".encode() + (name if isinstance(name, bytes) else name.encode())],
                           capture_output=True, check=True)
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")
