"""Shared helpers for the script tests: run a script, build a spec folder, build a git repo."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop", "scripts")


def run_script(name, *args, cwd=None, env=None, stdin=None):
    """Run a script as the orchestrator agent would and return (exit code, stdout, stderr)."""
    result = subprocess.run(
        [sys.executable, os.path.join(SCRIPTS, name), *args], capture_output=True, text=True, cwd=cwd, check=False,
        env={**os.environ, **(env or {})}, input=stdin,
    )
    return result.returncode, result.stdout, result.stderr


FAKE_GH_VIEW = """#!{python}
import os, sys
with open(os.environ.get("FAKE_GH_LOG", os.devnull), "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if "FAKE_GH_HEAD" not in os.environ:
    sys.exit(1)
print(os.environ["FAKE_GH_HEAD"])
"""


def fake_gh(case, env):
    """Put a stand-in gh first on PATH in env: 'gh pr view' prints FAKE_GH_HEAD, or fails when that is unset."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    path = os.path.join(folder.name, "gh")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(FAKE_GH_VIEW.replace("{python}", sys.executable))
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    env["PATH"] = folder.name + os.pathsep + os.environ["PATH"]
    env["FAKE_GH_LOG"] = os.path.join(folder.name, "calls.log")
    return folder.name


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
        self.repo = os.path.realpath(folder.name)
        self.git("init", "-q", "-b", "main")
        write(self.repo, "README.md", "start\n")
        self.base = self.commit("start")

    def git(self, *args, repo=None):
        """Run git in the repository (or another one) and return its output."""
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
        result = subprocess.run(
            ["git", "-C", repo or self.repo, *identity, *args], capture_output=True, text=True, check=True
        )
        return result.stdout.strip()

    def specs_repo(self):
        """Create a specs repo outside the production repo and return (its folder, this project's folder in it)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        specs = os.path.realpath(folder.name)
        self.git("init", "-q", "-b", "main", repo=specs)
        write(specs, "README.md", "specs\n")
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "start", repo=specs)
        return specs, os.path.join(specs, os.path.basename(self.repo))

    def commit(self, message):
        """Commit everything and return the commit hash."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


def bad_locks(path, sha):
    """Return {name: text} of tests lock files the strict schema refuses, each about one file and its sha256."""
    one = json.dumps(sha)
    files = f'{{"{path}": {one}}}'
    good = f'"T01": {{"files": {files}}}'
    texts = {
        "tasks as pairs": f'{{"changes": [], "tasks": [["T01", {{"files": {files}}}]]}}',
        "files as pairs": f'{{"changes": [], "tasks": {{"T01": {{"files": [["{path}", {one}]]}}}}}}',
        "duplicate task": f'{{"changes": [], "tasks": {{{good}, {good}}}}}',
        "duplicate file": f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{path}": {one}, "{path}": {one}}}}}}}}}',
        "duplicate tasks key": f'{{"changes": [], "tasks": {{{good}}}, "tasks": {{{good}}}}}',
        "tasks is a list": '{"changes": [], "tasks": []}',
        "top level is a list": "[]",
        "short hash": f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{path}": "abc"}}}}}}}}',
        "number hash": f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{path}": 7}}}}}}}}',
        "task is a list": '{"changes": [], "tasks": {"T01": []}}',
        "task has another key": f'{{"changes": [], "tasks": {{"T01": {{"files": {files}, "x": 1}}}}}}',
        "changes is an object": f'{{"changes": {{}}, "tasks": {{{good}}}}}',
        "change is not an object": f'{{"changes": ["x"], "tasks": {{{good}}}}}',
        "unknown top-level key": f'{{"changes": [], "extra": 1, "tasks": {{{good}}}}}',
    }
    for name, bad in {"absolute": "/etc/x", "parent": "../x", "inner parent": "a/../b", "backslash": "a\\\\b",
                      "dot slash": "./tests/x", "control": "tests/a\\nb"}.items():
        texts[f"path {name}"] = f'{{"changes": [], "tasks": {{"T01": {{"files": {{"{bad}": {one}}}}}}}}}'
    return texts
