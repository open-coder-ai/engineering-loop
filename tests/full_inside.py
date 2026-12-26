"""The full path's walk (full_walk) with the records folder inside the project."""
import os
import sys

import records_known
from full_walk import FullWalk
from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import records_witness  # noqa: E402


class FullInside(FullWalk):
    """A full run whose records lie in the project's own `.engineering-loop/`."""

    def specs_repo(self):
        """Make the records repository inside the project."""
        return records_known.make(self)

    def setUp(self):
        super().setUp()
        del self.env["ENGINEERING_LOOP_SPECS"]
        records_known.known(self.env["ENGINEERING_LOOP_HOME"], self.repo, os.path.basename(self.project))

    def py(self, script, words, code=0):
        """Type a script's line; the reservation is made here, as its step leaves it."""
        if script != "loop_features.py":
            return super().py(script, words, code)
        if words.startswith("add "):
            for name, text in ((".layout", "specs-layout: 2\n"), ("single/split.md", "kind: single\n"),
                               ("single/top/feature.md", "# Feature: top\n"),
                               ("single/top/claim", "Reserved: tool, branch loop/top\nReservation: x\n")):
                write(self.project, name, text)
            write(self.specs, ".gitignore", ".run/\n")
            self.git("add", "-A", repo=self.specs)
            self.git("commit", "-q", "-m", "chore: a feature", repo=self.specs)
            records_witness.seen(self.env["ENGINEERING_LOOP_HOME"], self.specs, "add")
        return ""
