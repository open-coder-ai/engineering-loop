"""A reviewer's blocking row that is neither fixed nor accepted stops `check pr` and stands in the run summary."""
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import close_review
import open_findings
import test_gate_close_review as close

ROW = "blocking: [behaviour] src/export.py:17 `--top 1` drops ties; input a b prints one line"
OTHER = "non-blocking: src/export.py:3 a name could be shorter"


class OpenFindings(close.CloseReviewGate):
    """A finished standalone run whose build reviewers wrote the findings files under test."""

    def cli(self, script, *args, stdin=None):
        """Run a plugin script; return (exit code, output)."""
        code, out, err = run_script(script, *args, env=self.env, stdin=stdin)
        return code, out + err

    def reviewed(self, *rows, name="findings-review.md", agent="reviewer-agent", task="T01", text=None):
        """Record one reviewer's begin and saved reply; return the file's path."""
        path = os.path.join(self.spec, ".run", "handoff", task, name)
        settings = os.path.join(self.home, "engineering-loop.md")
        code, out = self.cli("collect_run_summary.py", "begin", self.spec, "--stage", "build", "--agent", agent,
                             "--task", task, "--findings-file", path, "--settings", settings)
        self.assertEqual(code, 0, out)
        code, out = self.cli("collect_run_summary.py", "save-findings", self.spec, path, stdin=text or close.findings(*rows))
        self.assertEqual(code, 0, out)
        return path

    def ready(self):
        """Build and verify, without the push: these tests read which findings `check pr` lists, so they need none."""
        self.small_task()
        self.verify()
        self.head = self.git("rev-parse", "HEAD")
        with open(os.path.join(self.home, "engineering-loop.md"), "w", encoding="utf-8") as handle:
            handle.write("Budget per run: 50 agent runs · none tokens\n")

    def listed(self):
        """Return `check pr`'s findings but the ones about the push this run did not make."""
        _, out, err = self.gate("pr")
        found = [line for line in (out + err).splitlines() if line.startswith("- ")]
        self.assertTrue(found, out + err)  # the push is missing, so there is always one
        return "\n".join(line for line in found if "push" not in line.lower())

    def passes(self):
        """Assert `check pr` lists nothing but the missing push."""
        self.assertEqual(self.listed(), "")

    def refused(self):
        """Return `check pr`'s findings, asserting there is one besides the missing push."""
        found = self.listed()
        self.assertNotEqual(found, "")
        return found

    def summary(self):
        """Write the run summary from the production repo and return its text."""
        code, out = self.cli("collect_run_summary.py", "write", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_an_unfixed_blocking_finding_stops_check_pr_and_stands_in_the_summary(self):
        self.ready()
        self.reviewed(ROW)
        text = self.refused()
        self.assertIn("review: open blocking finding", text)
        self.assertIn("accept-finding", text)
        summary = self.summary()
        self.assertIn("- Open blocking findings (not fixed", summary)
        self.assertIn("drops ties", summary)
        self.assertNotIn("- Verify: pass", summary)

    def test_a_security_reviewers_row_stops_check_pr(self):
        self.ready()
        self.reviewed(ROW, name="findings-security.md", agent="security-reviewer-agent")
        self.assertIn("open blocking finding", self.refused())

    def test_a_finding_fixed_and_seen_by_a_fresh_reviewer_passes(self):
        self.ready()
        self.reviewed(ROW)
        self.refused()
        self.reviewed(OTHER, name="findings-review-round2.md")
        self.passes()
        self.assertNotIn("Open blocking findings", self.summary())

    def test_a_later_round_that_keeps_the_row_stays_refused(self):
        self.ready()
        self.reviewed(ROW)
        self.reviewed(ROW, name="findings-review-round2.md")
        self.refused()

    def test_another_reviewers_clean_file_closes_nothing(self):
        self.ready()
        self.reviewed(ROW)
        self.reviewed(OTHER, name="findings-security.md", agent="security-reviewer-agent")
        self.reviewed(OTHER, task="T02")
        self.refused()

    def test_a_finding_of_the_kind_that_does_not_block_passes(self):
        self.ready()
        self.reviewed(OTHER)
        self.passes()

    def test_a_row_its_reviewer_withdrew_passes(self):
        self.ready()
        first = self.reviewed(ROW)
        code, out = self.cli("collect_run_summary.py", "send-back", self.spec, "--task", "T01", "--findings", first,
                             "--row", "1")
        self.assertEqual(code, 0, out)
        reply = self.reviewed(name="findings-review-recheck.md",
                              text=f"withdrawn: {ROW}\nfindings: 0 blocking, 0 non-blocking\n")
        self.refused()
        code, out = self.cli("collect_run_summary.py", "recheck", self.spec, "--task", "T01", "--findings", first,
                             "--reply", reply)
        self.assertEqual(code, 0, out)
        self.passes()

    def test_a_row_accepted_for_this_head_is_open_no_longer(self):
        """The accept record is stubbed at its reader: this tests what the gate does with a row already accepted."""
        self.ready()
        self.reviewed(ROW)
        with mock.patch.object(close_review, "accepted_rows", return_value={}):
            (ident, _, _), = open_findings.split_rows(self.spec, self.head)[0]
        for head, still_open in ((self.head, 0), ("c" * 40, 1)):
            with mock.patch.object(close_review, "accepted_rows", return_value={(head, ident): "read"}):
                left, taken, broken = open_findings.split_rows(self.spec, self.head)
                self.assertEqual((len(left), len(taken), broken), (still_open, 1 - still_open, []))
                self.assertEqual(len(open_findings.pr_findings(self.spec, self.head)), still_open)

    def test_an_accepted_review_row_is_no_trace_of_a_close_review(self):
        self.ready()
        key = os.path.realpath(self.spec)
        for rows, seen in (([{"of": "review"}], []), ([{}], ["a row a person accepted"])):
            with mock.patch.object(close_review, "held_record", return_value={key: rows}):
                self.assertEqual(close_review.artefacts(self.spec, []), seen)

    def test_amending_the_return_as_a_wrong_report_closes_nothing(self):
        self.ready()
        self.reviewed(ROW)
        code, out = self.cli("collect_run_summary.py", "end", self.spec, "--stage", "build", "--agent",
                             "reviewer-agent", "--task", "T01", "--amend", "--wrong-report")
        self.assertEqual(code, 0, out)
        self.refused()

    def test_rows_edited_out_of_the_file_are_refused(self):
        self.ready()
        path = self.reviewed(ROW)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(close.findings(OTHER))
        self.assertIn("no longer matches the count", self.refused())


def load_tests(loader, tests, pattern):
    """Run this class's own tests only, not the close review's that it takes its setup from."""
    return unittest.TestSuite(OpenFindings(name) for name in OpenFindings.__dict__ if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
