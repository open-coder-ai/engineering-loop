"""Shared fixtures and the scratch-folder case for the import_spec_publish tests."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "import_spec")
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SAMPLES = {"speckit": "speckit/001-shared-list", "openspec": "openspec/changes/add-quiet-hours",
           "bmad": "bmad/prd-plant-care"}
SIX = ("brief.md", "rules.md", "decisions.md", "backlog.md", "preflight.md", "human-checks.md")
DOCUMENTS = ("brief.md", "rules.md", "decisions.md", "preflight.md", "human-checks.md", "split.md")


def read(folder, name):
    """Return one file of a folder."""
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return handle.read()


class Case(unittest.TestCase):
    """A scratch folder for each test, and the staging folders the skill would have written."""

    def setUp(self):
        """Make the scratch folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)

    def stage(self, names=SIX, name="stage"):
        """Stage one small file for each name, as the skill does in a scratch folder; return the folder."""
        folder = os.path.join(self.tmp, name)
        for each in names:
            write(folder, each, f"# {each}\n")
        return folder

    def split_stage(self, features=("setup", "keep-one-list"), name="stage"):
        """Stage a layout-2 split: five documents, its split.md and a feature file for each feature."""
        folder = self.stage(DOCUMENTS, name)
        write(folder, "split.md", "kind: project\n")
        for feature in features:
            write(folder, f"{feature}/feature.md", f"# Feature: {feature}\n")
        return folder

    def publish(self, stage, out, *extra):
        """Run the publisher; return (exit code, stdout, stderr)."""
        return run_script("import_spec_publish.py", "publish", stage, "--out", out, *extra)
