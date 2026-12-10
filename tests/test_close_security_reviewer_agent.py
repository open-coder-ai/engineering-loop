"""The close security reviewer agent's text only uses finding rows that the findings check accepts."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import collect_run_summary  # noqa: E402

AGENT = os.path.join(SCRIPTS, "..", "skills", "ship", "agents", "close-security-reviewer-agent.md")


class CloseReviewerRows(unittest.TestCase):
    """An unread changed file is a non-blocking row, never a row type the check refuses."""

    def test_a_not_read_row_passes_the_findings_check(self):
        text = "non-blocking: a.bin:1 not read: a.bin is binary\nfindings: 0 blocking, 1 non-blocking\n"
        counts, message = collect_run_summary.check_findings(text, "findings-close-security.md")
        self.assertEqual(counts, (0, 1), message)

    def test_a_bare_not_read_line_is_refused(self):
        text = "none: x\nnot read: a.bin\nfindings: 0 blocking, 0 non-blocking\n"
        counts, _ = collect_run_summary.check_findings(text, "findings-close-security.md")
        self.assertIsNone(counts)

    def test_the_agent_text_asks_for_the_accepted_form(self):
        with open(AGENT, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("`not read:` line", text)
        self.assertIn("`non-blocking:` row whose text starts `not read: [path]`", text)


if __name__ == "__main__":
    unittest.main()
