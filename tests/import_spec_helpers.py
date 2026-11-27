"""Shared fixtures and the scratch-folder case for the import_spec tests."""
import os
import re
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "import_spec")
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
CASE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder", "preflight.md")
SAMPLES = {"speckit": "speckit/001-shared-list", "openspec": "openspec/changes/add-quiet-hours",
           "bmad": "bmad/prd-plant-care"}
# What the unfilled preflight.md and the unset first test command refuse, in the order check_backlog.py reports them.
UNFILLED = [
    "preflight.md: Budget has no positive number of sessions",
    "preflight.md: Budget has no positive number of tokens or none",
    "preflight.md: Budget has no positive number of hours or none",
    "preflight.md: Budget has no positive whole number of agent runs per item",
    "preflight.md: Per session has no positive whole number of turns or none",
    "preflight.md: Per session has no positive number of usd or none",
    "preflight.md: Time limit per item has no positive number of hours",
]
NO_TESTS = ("backlog.md: the repo has no working test command, so the first item must be a 'skeleton' item with "
            "'After: none'")
RULE_FINDINGS = [f"rules.md: P{number} names 'to fill in', which is not an enforcement "
                 "(test, guardrail, sensitive path, check pack, gate)" for number in (1, 2)]


def findings(folder):
    """Return the findings check_backlog.py gives a folder."""
    code, out, _ = run_script("check_backlog.py", "check", folder)
    return code, [line[2:] for line in out.splitlines() if line.startswith("- ")]


def read(folder, name):
    """Return one file of a folder."""
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return handle.read()


def fill_in(folder, rules=False):
    """Fill in preflight.md from the built-in project case, as a person would; optionally also each rule's enforcement."""
    branch = re.search(r"Project branch: (\S+)", read(folder, "preflight.md")).group(1)
    with open(CASE, encoding="utf-8") as handle:
        write(folder, "preflight.md", handle.read().replace("project/tally", branch))
    if rules:
        write(folder, "rules.md", read(folder, "rules.md").replace("to fill in | to fill in | to fill in", "gate | none | none"))


class Case(unittest.TestCase):
    """A scratch folder for each test."""

    def setUp(self):
        """Make the scratch folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)

    def importing(self, kind, *extra, source=None):
        """Import one sample into a fresh folder and return (exit code, stdout, stderr, folder)."""
        self.count = getattr(self, "count", 0) + 1
        out = os.path.join(self.tmp, f"{kind}-out-{self.count}")
        code, text, error = run_script("import_spec.py", source or os.path.join(FIXTURES, SAMPLES[kind]), "--out", out, *extra)
        return code, text, error, out
