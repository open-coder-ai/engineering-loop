"""A lean run for the end's tests: a repository with an origin, a stand-in record and a stand-in gh."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, write
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import lean_end_git  # noqa: E402

POINTS = ("Request:\n{request}\nP1: " + data.SENTENCES[0] + "\nFiles: export.py\nTouches: none\n"
          "Assumed: {assumed}\n")


def record_module(held):
    """Return a stand-in for lean_record over a dict, with the three calls the end uses."""
    module = types.ModuleType("lean_record")
    module.get = lambda spec, name, default=None: held.get(name, default)
    module.put = lambda spec, name, value: held.__setitem__(name, value)
    module.is_lean = lambda spec: True
    return module


class LeanCase(RepoCase):
    """A run on branch loop/since-date with a changed, uncommitted file."""

    def setUp(self):
        super().setUp()
        self.git("switch", "-q", "-c", "loop/since-date")
        self.specs, _ = self.specs_repo()
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com")):
            self.git("config", key, value, repo=self.specs)
        self.spec = os.path.join(self.specs, "project", "since-date")
        self.run = os.path.join(self.spec, ".run")
        os.makedirs(self.run)
        self.points()
        self.record = {"facts": data.facts(), "choice": data.SMALL}
        patcher = mock.patch.dict(sys.modules, {"lean_record": record_module(self.record)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ctx = types.SimpleNamespace(
            repo=self.repo, spec=self.spec, run=self.run, feature="since-date", branch="loop/since-date",
            base=self.git("rev-parse", "HEAD").strip(), default="main",
            settings=os.path.join(self.specs, "project", "engineering-loop.md"), flags={})
        self.pull, self.check_rows, self.gh_error = None, None, ""
        real = lean_end_git.process
        fake = mock.patch.object(lean_end_git, "process", lambda ctx, argv, seconds=120: (
            self.gh(argv) if argv[0] == "gh" else real(ctx, argv, seconds)))
        fake.start()
        self.addCleanup(fake.stop)

    def points(self, request="Add a date filter to the export", assumed="none"):
        """Write points.md."""
        write(self.run, "points.md", POINTS.format(request=request, assumed=assumed))

    def gh(self, argv):
        """Answer the two gh calls the end makes."""
        if argv[2] == "list":
            out = json.dumps([self.pull] if self.pull else [])
        else:
            out = "" if self.check_rows is None else json.dumps([{"bucket": row} for row in self.check_rows])
        return subprocess.CompletedProcess(argv, 1 if self.gh_error else 0, "" if self.gh_error else out,
                                           self.gh_error or ("no checks reported" if not out else ""))

    def origin(self):
        """Give the repository an origin that holds main."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        bare = allow_remote(os.path.realpath(folder.name))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", bare], check=True)
        self.git("remote", "add", "origin", bare)
        self.git("push", "-q", "origin", "main")

    def change(self):
        """Write the run's change."""
        for name in ("export.py", "tests/test_export.py"):
            write(self.repo, name, "x = 1\n")

    def printed(self, call, *args):
        """Return (what the call returned, what it printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = call(*args)
        return code, out.getvalue()
