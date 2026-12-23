"""Shared fixtures and the scratch-folder case for the import_spec_publish tests."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import import_spec_publish  # noqa: E402
import import_spec_publish_write  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "import_spec")
EXPECTED = os.path.join(FIXTURES, "expected")  # what the old importer wrote for each sample, and the skill must match
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SAMPLES = {"speckit": "speckit/001-shared-list", "openspec": "openspec/changes/add-quiet-hours",
           "bmad": "bmad/prd-plant-care"}
SIX = ("brief.md", "rules.md", "decisions.md", "backlog.md", "preflight.md", "human-checks.md")
DOCUMENTS = ("brief.md", "rules.md", "decisions.md", "preflight.md", "human-checks.md", "split.md")
FEATURES = ("alert-sender", "settings")


def read(folder, name):
    """Return one file of a folder."""
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return handle.read()


def creating_call():
    """Return (owner, name) of the call that creates a file: os.open, or on Windows the held folder's open_file."""
    if import_spec_publish_write.DIR_FD:
        return import_spec_publish.os, "open"
    return import_spec_publish_write.below, "open_file"


class Case(unittest.TestCase):
    """A scratch git work tree (the specs repo) for each test, and the staging folders the skill would have written."""

    def setUp(self):
        """Make the scratch specs repo."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.count = 0
        work = tempfile.TemporaryDirectory()  # where the publisher is started from: not in the specs repo
        self.addCleanup(work.cleanup)
        self.cwd = os.path.realpath(work.name)
        known = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.tmp})  # the specs repo the loop knows
        known.start()
        self.addCleanup(known.stop)

    def stage(self, kind="openspec"):
        """Copy what the importer wrote for one sample into a new staging folder; return it."""
        self.count += 1
        folder = os.path.join(self.tmp, ".staging", f"{kind}-{self.count}")
        shutil.copytree(os.path.join(EXPECTED, kind), folder)
        return folder

    def split_stage(self, split="openspec-split"):
        """Stage a layout-2 split for a split of this name: five documents, its split.md and a feature file each."""
        stage = self.stage("openspec-split")
        for name in ("brief.md", "preflight.md"):
            self.edit(stage, name, "project/openspec-split", f"project/{split}")
        return stage

    def edit(self, stage, name, old, new):
        """Replace text in one staged file; return the stage."""
        text = read(stage, name)
        self.assertIn(old, text)
        write(stage, name, text.replace(old, new, 1))
        return stage

    def publish(self, stage, out, *extra):
        """Run the publisher; return (exit code, stdout, stderr)."""
        return run_script("import_spec_publish.py", "publish", stage, "--out", out, *extra, cwd=self.cwd)

    def other_repo(self):
        """Return a second git work tree the loop does not know as a specs repo."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        subprocess.run(["git", "init", "-q", folder.name], check=True)
        return os.path.realpath(folder.name)
