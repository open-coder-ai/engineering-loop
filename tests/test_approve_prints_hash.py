"""Tests for G-5: `check_backlog.py approve <split>` prints the approved content, and the re-pin words when one is open.

The printed 12 digits are fed to the real `project_run.py resume --approval` (condition 2), and the printed next line
to project_run's real argparse, so that no person computes, guesses or probes the hash.
"""
import contextlib
import io
import os
import re
import unittest
from unittest import mock

from test_amend_text import parses
from test_project_repin_layout2 import Repin

import approval_chain
import check_backlog

CONTENT = re.compile(r"^approved content: ([0-9a-f]{12})$", re.MULTILINE)
NEXT = re.compile(r"^next: (project_run\.py .*)$", re.MULTILINE)


class ApprovePrints(Repin):
    """The real approve command on the sandbox split, after an amendment is opened (or not)."""

    def approve_real(self, *names):
        """Run the real approve_split on the split with the folder's own check passed (the sandbox is not a full
        intake folder); return (exit code, output). Everything it writes and prints is the real code's."""
        said = io.StringIO()
        with mock.patch.object(check_backlog, "run_check", return_value=(0, "")), \
                mock.patch.object(check_backlog, "approve_refusals", return_value=[]), \
                contextlib.redirect_stdout(said):
            code = check_backlog.approve_split(self.folder, "Pat", list(names))
        return code, said.getvalue()

    def test_the_printed_twelve_is_what_condition_2_accepts(self):
        self.amend()
        code, out = self.approve_real("beta", "gamma")
        self.assertEqual(code, 0, out)
        printed = CONTENT.search(out).group(1)
        with open(os.path.join(self.folder, "approval.json"), encoding="utf-8") as handle:
            on_disk = handle.read()
        self.assertEqual(printed, approval_chain.content_of(on_disk)[:12])
        done = self.person_run("resume", "--approval", printed)
        self.assertEqual(done[0], 0, done)

    def test_an_open_amendment_prints_the_next_words_and_they_parse(self):
        self.amend()
        code, out = self.approve_real("beta", "gamma")
        self.assertEqual(code, 0, out)
        printed = CONTENT.search(out).group(1)
        words = NEXT.search(out).group(1).split()
        self.assertEqual(words[:4], ["project_run.py", "resume", "--approval", printed])
        self.assertIsNone(parses("project_run.py", ["resume", "--approval", printed, "--split", self.SPLIT,
                                                    "--repo", "<production repo>"]))
        self.assertIn(f"--split {self.SPLIT} --repo <production repo>", out)

    def test_with_no_amendment_there_is_no_next_line_and_the_other_lines_stand(self):
        code, out = self.approve_real("beta", "gamma")
        self.assertEqual(code, 0, out)
        self.assertIsNotNone(CONTENT.search(out))
        self.assertIsNone(NEXT.search(out))
        kept = [line for line in out.splitlines() if not line.startswith("approved content: ")]
        self.assertTrue(kept[0].startswith("approved: feature beta"), kept)
        self.assertTrue(any(line.startswith("approved: approval.json written in") for line in kept), kept)
        self.assertTrue(any(line.startswith("settings: ") for line in kept), kept)

    def test_a_status_json_that_is_not_an_object_is_no_amendment_and_does_not_fail(self):
        for text in ("", "[]", "{", '{"amending": null}'):
            with open(os.path.join(self.folder, "status.json"), "w", encoding="utf-8") as handle:
                handle.write(text)
            self.assertFalse(check_backlog.open_amendment(self.folder), text)
        self.assertFalse(check_backlog.open_amendment(os.path.join(self.folder, "missing")))


if __name__ == "__main__":
    unittest.main()
