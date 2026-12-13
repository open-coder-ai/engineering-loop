"""FM-4g2: folder mode's finish. A folder project whose items are delivered is finished through
project_run.finish, whose one switch line sends a folder-mode project to project_finish_folder: the record
is written at the chain tip, the suite runs on a copy of it, and the run's handoff folder is written under
the check folder.

The fixture is test_project_verify_folder's FolderProject: a plain project folder, one delivered item (W001),
an approved project folder and a drafted record. Each stop and refusal has its own test.
"""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_project_verify_folder import FolderProject

sys.path.insert(0, SCRIPTS)
import project_finish_folder  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402

RECORD = project_verify.RECORD
HANDOFF = "handoff"


class Finish(FolderProject):
    """A folder project with one delivered item, finished through the driver's finish."""

    def setUp(self):
        """The check folder is the specs folder; the loop clears status["stopped"] before each finish, as here."""
        super().setUp()
        self.ctx["folder"] = self.specs
        self.status["stopped"] = None

    def finish(self, status=None, checked=False):
        """Run project_run.finish with the status saves and the publish stood in for, as git mode's tests do; return
        (exit code, what it printed)."""
        with mock.patch.object(project_run, "save"), mock.patch.object(project_run, "publish"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = project_run.finish(self.ctx, self.status if status is None else status, checked=checked)
        return code, out.getvalue()

    def handoff_files(self):
        """Return the text of each file in the handoff folder, by name; an empty dict when there is none."""
        folder = os.path.join(self.specs, HANDOFF)
        if not os.path.isdir(folder):
            return {}
        found = {}
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                found[name] = handle.read()
        return found


class Finished(Finish):
    """One delivered item, finished: the record stands and the handoff carries the item's change."""

    def test_one_delivered_item_finishes_with_a_record_and_a_handoff(self):
        """Exit 0, the record stands with only the stub findings, and the handoff holds the item's change."""
        code, out = self.finish()
        self.assertEqual(code, 0, out)
        self.assertEqual(project_verify.findings(self.specs, self.folder, saved=False, stubs=False), [])
        files = self.handoff_files()
        self.assertEqual(sorted(files), ["change.diff", RECORD])
        self.assertIn("+alpha", files["change.diff"])
        self.assertIn("alpha.txt", files["change.diff"])
        self.assertIsNone(self.status["stopped"])

    def test_the_last_line_says_local_run_and_nothing_suggests_a_pull_request(self):
        """The printed record says no forge checked it; no gh command is printed or suggested."""
        code, out = self.finish()
        self.assertEqual(code, 0, out)
        self.assertIn("local run, not CI", out.splitlines()[-1])
        self.assertIn(f"handoff: {os.path.join(self.specs, HANDOFF)}", out)
        self.assertNotIn("gh pr create", out)

    def test_a_second_finish_on_the_same_tip_rewrites_the_handoff_identically(self):
        """The handoff is written from the started snapshot to the tip: a second finish leaves the same files."""
        self.finish()
        first = self.handoff_files()
        self.assertEqual(self.finish()[0], 0)
        self.assertEqual(self.handoff_files(), first)


class Stops(Finish):
    """Each reason the finish stops: the staging edits, a red suite, an incomplete project. Nothing is handed over."""

    def test_a_staging_edit_before_finish_stops_it_and_records_the_outside_range(self):
        """The edit is named in status["outside"] from the delivered tip, and the stop says a person accepts it."""
        with open(os.path.join(self.folder, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")
        code, out = self.finish()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.status["stopped"]["reason"], "staging was changed outside the driver")
        self.assertIn("project_run.py accept", self.status["stopped"]["needs"])
        self.assertEqual(self.status["outside"], [{"from": self.status["delivered_tip"], "to": "live",
                                                   "paths": ["a.txt"]}])
        self.assertEqual(self.handoff_files(), {})

    def test_a_red_suite_stops_the_finish_with_the_git_mode_reason(self):
        """The suite runs on a copy of the tip; a failing command stops the finish as it does in git mode."""
        self.ctx["cfg"]["suite"] = ["python3 red.py"]
        code, out = self.finish()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.status["stopped"]["reason"], "the project branch is red (python3 red.py)")
        self.assertEqual(self.handoff_files(), {})

    def test_an_incomplete_project_stops_as_incomplete(self):
        """An item that failed leaves the project incomplete: the record is written, nothing is handed over."""
        self.status["items"]["W002"] = {**project_run.new_item(), "state": "failed"}
        code, out = self.finish()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.status["stopped"]["reason"],
                         "the project is incomplete: items are failed, parked or blocked")
        self.assertEqual(self.handoff_files(), {})


class Refused(Finish):
    """A merged item whose commit is not a 64-character snapshot hash is refused, naming the item."""

    def test_a_merged_item_without_a_snapshot_hash_is_refused_naming_the_item(self):
        """The commit is git's 40-character form: the finish refuses before any record is written."""
        self.status["items"]["W001"]["commit"] = "a" * 40
        with self.assertRaises(project_run.Refused) as caught:
            self.finish()
        self.assertIn("W001", str(caught.exception))
        self.assertEqual(self.handoff_files(), {})


if __name__ == "__main__":
    unittest.main()
