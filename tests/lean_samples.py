"""Small sample projects for the lean facts tests: a base commit, the change in the working tree, take()."""
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import lean_facts  # noqa: E402
import loop_paths  # noqa: E402

PY = sys.executable.replace("\\", "/")
UNITTEST = f"{PY} -m unittest discover -s tests -t ."
PYTEST = f"{PY} -m pytest -q"

SOURCE = "def greet(name):\n    return 'hello ' + name\n"
ADDED = SOURCE + "\n\ndef shout(name):\n    return greet(name).upper()\n"
OLD_TEST = ("import unittest\n\nimport app\n\n\nclass Greet(unittest.TestCase):\n"
            "    def test_greet(self):\n        self.assertEqual(app.greet('a'), 'hello a')\n")
NEW_TEST = ("import unittest\n\nimport app\n\n\nclass Shout(unittest.TestCase):\n"
            "    def test_shout(self):\n        self.assertEqual(app.shout('a'), 'HELLO A')\n")
BASE = {"app.py": SOURCE, "tests/__init__.py": "", "tests/test_greet.py": OLD_TEST}
CHANGE = {"app.py": ADDED, "tests/test_shout.py": NEW_TEST}
SHOUT = "tests/test_shout.py::Shout::test_shout"


def write(root, files):
    """Write {path: text} under root; a text of None removes the file."""
    for path, text in files.items():
        target = os.path.join(root, path)
        if text is None:
            os.remove(target)
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)


def git(repo, *args):
    """Run git in the sample."""
    command = ["git", "-C", repo, "-c", "user.name=s", "-c", "user.email=s@localhost", *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


class Project:
    """One sample: base files committed, then the change, then the run folder's two files."""

    def __init__(self, case, base=None, change=None, points="P1: shout", shown="", commands=UNITTEST, lint="none",
                 limit=None, request="Add what is asked."):
        root = tempfile.mkdtemp(prefix="lean-sample-")
        case.addCleanup(loop_paths.rmtree, root, ignore_errors=True)
        self.repo, self.run = os.path.join(root, "repo"), os.path.join(root, "run")
        settings = os.path.join(root, "engineering-loop.md")
        text = f"- Unit tests: `{commands}`\n- Lint / format / type check: `{lint}`\n"
        write(root, {"engineering-loop.md": text + (f"- Command time limit: {limit}\n" if limit else "")})
        write(self.repo, BASE if base is None else base)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        base_sha = git(self.repo, "rev-parse", "HEAD")
        change = CHANGE if change is None else change
        write(self.repo, change)
        also = ", ".join(sorted(set(change) - {"app.py"}))  # what a builder would name besides the points' file
        write(self.run, {"points.md": f"Request:\n{request}\n{points}\nFiles: app.py\nTouches: none\n",
                         "shown.md": f"{shown or f'P1: {SHOUT}'}".rstrip() + (f"\nAlso: {also}\n" if also else "\n")})
        self.ctx = SimpleNamespace(repo=self.repo, run=self.run, spec=os.path.dirname(self.run), base=base_sha, settings=settings, flags={})

    def take(self):
        """Return the facts."""
        return lean_facts.take(self.ctx)
