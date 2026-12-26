"""The full path's walk (full_walk) with the records folder inside the project."""
import os

import records_known
from full_walk import FullWalk


class FullInside(FullWalk):
    """A full run whose records lie in the project's own `.engineering-loop/`."""

    def specs_repo(self):
        """Make the records repository inside the project."""
        return records_known.make(self)

    def setUp(self):
        super().setUp()
        del self.env["ENGINEERING_LOOP_SPECS"]
        records_known.known(self.env["ENGINEERING_LOOP_HOME"], self.repo, os.path.basename(self.project))

